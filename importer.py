#!/usr/bin/env python3

import calendar
import fcntl
import json
import os
import re
from datetime import datetime, timezone
from threading import Event
from urllib.parse import urlparse

import requests
from requests.exceptions import TooManyRedirects
from selection_policy import (
    SelectionPolicyEvaluator,
    TitlePolicyEvaluator,
    parse_policy_yaml,
)

DEFAULT_BATCH_SIZE = 100
DEFAULT_PAGE_LIMIT = 100
DEFAULT_TWEET_ID_PROPERTY = "Tweet ID"
NOTION_VERSION = "2022-06-28"
SOURCE_MODE_X_API = "x_api"
SOURCE_MODE_X_ARCHIVE = "x_archive"


class ImportCancelled(Exception):
    pass


def parse_archive_twitter_date(value):
    if not value:
        raise ValueError("Tweet missing created_at value")
    dt = datetime.strptime(value, "%a %b %d %H:%M:%S %z %Y")
    return dt.astimezone(timezone.utc)


def to_api_datetime(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def normalize_api_token(token):
    value = (token or "").strip()
    if value.lower().startswith("bearer "):
        value = value[7:].strip()
    return value


def parse_flexible_date(value, is_end=False):
    if not value:
        return None

    value = value.strip()

    if len(value) == 10:  # YYYY-MM-DD
        dt = datetime.strptime(value, "%Y-%m-%d")
        if is_end:
            dt = dt.replace(hour=23, minute=59, second=59)
        return dt.replace(tzinfo=timezone.utc)

    if len(value) == 7:  # YYYY-MM
        year, month = map(int, value.split("-"))
        if is_end:
            last_day = calendar.monthrange(year, month)[1]
            dt = datetime(year, month, last_day, 23, 59, 59)
        else:
            dt = datetime(year, month, 1, 0, 0, 0)
        return dt.replace(tzinfo=timezone.utc)

    if len(value) == 4:  # YYYY
        year = int(value)
        if is_end:
            dt = datetime(year, 12, 31, 23, 59, 59)
        else:
            dt = datetime(year, 1, 1, 0, 0, 0)
        return dt.replace(tzinfo=timezone.utc)

    raise ValueError(
        f"Unsupported date format: {value}. Use YYYY or YYYY-MM or YYYY-MM-DD"
    )


def parse_date_range(date_from_str, date_to_str):
    dt_from = parse_flexible_date(date_from_str, is_end=False)
    dt_to = parse_flexible_date(date_to_str, is_end=True)

    if dt_from and dt_to and dt_from > dt_to:
        raise ValueError("The 'From' date must be earlier than or equal to the 'To' date.")

    return dt_from, dt_to


def parse_tweet_datetime(created_at):
    return datetime.strptime(created_at, "%Y-%m-%dT%H:%M:%S.%fZ").replace(
        tzinfo=timezone.utc
    )


def is_in_date_range(tweet, dt_from, dt_to):
    tweet_dt = parse_tweet_datetime(tweet["created_at"])

    if dt_from and tweet_dt < dt_from:
        return False
    if dt_to and tweet_dt > dt_to:
        return False
    return True


def studio_name_from_url(url):
    if not url:
        return None

    domain = urlparse(url).netloc.lower().replace("www.", "")
    stem = domain.split(".")[0]

    # Best-effort prettifying:
    stem = stem.replace("&", " and ")
    parts = re.split(r"[-_]+", stem)
    title = " ".join(part.title() for part in parts if part).strip()
    return title or None


def clean_tweet_text(text):
    if not text:
        return ""

    text = re.sub(r"\s*https://t\.co/\w+\s*$", "", text)
    return text.strip()


def starts_with_short_mdash_prefix(text):
    return bool(
        re.match(r"^[A-Za-zÀ-ÿ0-9_]+(?:\s+[A-Za-zÀ-ÿ0-9_]+)?\s+—\s+", text)
    )


class TweetSource:
    def resolve_identity(self):
        raise NotImplementedError

    def fetch_posts_and_replies(self, dt_from=None, dt_to=None):
        raise NotImplementedError


class XApiTweetSource(TweetSource):
    def __init__(self, importer):
        self.importer = importer

    def resolve_identity(self):
        return self.importer.resolve_user_id()

    def fetch_posts_and_replies(self, dt_from=None, dt_to=None):
        return self.importer.fetch_posts_and_replies(dt_from=dt_from, dt_to=dt_to)


class XArchiveTweetSource(TweetSource):
    def __init__(self, importer, archive_path):
        self.importer = importer
        self.archive_path = (archive_path or "").strip()
        if not self.archive_path:
            raise ValueError("Archive path is required for local archive mode.")
        if not os.path.isdir(self.archive_path):
            raise ValueError(f"Archive path is not a directory: {self.archive_path}")

    def resolve_identity(self):
        username = self._extract_username()
        self.importer.username = username.lstrip("@")
        self.importer.user_id = f"archive:{self.importer.username}"
        self.importer.log(f"Resolved archive username: @{self.importer.username}")
        return self.importer.user_id

    def fetch_posts_and_replies(self, dt_from=None, dt_to=None):
        payload = self._load_tweets_payload()
        posts = []
        replies = []
        total_tweets_seen = 0
        tweets_in_date_range = 0

        for row in payload:
            self.importer.check_cancelled()
            tweet = row.get("tweet", row)
            if not isinstance(tweet, dict):
                continue
            total_tweets_seen += 1

            normalized = self._normalize_tweet(tweet)
            if not normalized.get("id"):
                continue

            in_range = not self.importer.policy.selection.respect_date_range or is_in_date_range(
                normalized, dt_from, dt_to
            )
            if in_range:
                tweets_in_date_range += 1

            if normalized.get("referenced_tweets"):
                # Replies supply studio links, even across a date-range boundary.
                replies.append(normalized)
            elif in_range:
                posts.append(normalized)

        posts = [
            tweet
            for tweet in posts
            if self.importer.selection_evaluator.should_import(
                tweet, clean_tweet_text(tweet.get("text", ""))
            )
        ]

        post_ids = {post["id"] for post in posts}
        replies = [reply for reply in replies if any(
            ref.get("type") == "replied_to" and ref.get("id") in post_ids
            for ref in reply.get("referenced_tweets", [])
        )]

        if self.importer.policy.selection.respect_date_range:
            self.importer.log(
                f"Date filter active: from={dt_from.isoformat() if dt_from else 'none'}, "
                f"to={dt_to.isoformat() if dt_to else 'none'}"
            )
        else:
            self.importer.log("Date filter disabled by policy (selection.respect_date_range=false)")
        self.importer.log(f"Tweets loaded from archive: {total_tweets_seen}")
        self.importer.log(f"Tweets in date range: {tweets_in_date_range}")
        self.importer.log(f"Top-level posts in range: {len(posts)}")
        self.importer.log(f"Replies available for selected posts: {len(replies)}")
        if total_tweets_seen > 0 and tweets_in_date_range == 0:
            self.importer.log(
                "Warning: all archive tweets were outside the selected date range. "
                "Clear From/To fields or widen the range."
            )
        return posts, replies

    def _normalize_tweet(self, tweet):
        created_at = to_api_datetime(parse_archive_twitter_date(tweet.get("created_at")))
        media_urls = []
        for media in tweet.get("extended_entities", {}).get("media", []):
            if media.get("media_url_https"):
                media_urls.append(media["media_url_https"])
            elif media.get("media_url"):
                media_urls.append(media["media_url"])

        entities_urls = []
        for url_item in tweet.get("entities", {}).get("urls", []):
            expanded = (
                url_item.get("expanded_url")
                or url_item.get("expanded")
                or url_item.get("url")
            )
            if expanded:
                entities_urls.append({"expanded_url": expanded})

        references = []
        if tweet.get("in_reply_to_status_id_str"):
            references.append(
                {"type": "replied_to", "id": str(tweet.get("in_reply_to_status_id_str"))}
            )
        if tweet.get("quoted_status_id_str"):
            references.append(
                {"type": "quoted", "id": str(tweet.get("quoted_status_id_str"))}
            )
        if tweet.get("retweeted_status_id_str"):
            references.append(
                {"type": "retweeted", "id": str(tweet.get("retweeted_status_id_str"))}
            )

        return {
            "id": str(tweet.get("id_str") or tweet.get("id") or ""),
            "created_at": created_at,
            "text": tweet.get("full_text") or tweet.get("text") or "",
            "entities": {"urls": entities_urls},
            "referenced_tweets": references,
            "_media_urls": media_urls,
        }

    def _load_tweets_payload(self):
        candidates = [
            os.path.join(self.archive_path, "data", "tweets.js"),
            os.path.join(self.archive_path, "data", "tweet.js"),
            os.path.join(self.archive_path, "tweets.js"),
            os.path.join(self.archive_path, "tweet.js"),
        ]
        for candidate in candidates:
            if os.path.isfile(candidate):
                return self._load_js_array(candidate)
        raise ValueError(
            "Could not find tweets archive file. Expected one of: "
            "data/tweets.js, data/tweet.js, tweets.js, tweet.js"
        )

    def _extract_username(self):
        candidates = [
            os.path.join(self.archive_path, "data", "account.js"),
            os.path.join(self.archive_path, "account.js"),
        ]
        for candidate in candidates:
            if not os.path.isfile(candidate):
                continue
            payload = self._load_js_array(candidate)
            if not payload:
                continue
            account_block = payload[0].get("account", payload[0])
            username = (
                account_block.get("username")
                or account_block.get("screen_name")
                or account_block.get("accountId")
            )
            if username:
                return str(username)
        raise ValueError(
            "Could not determine username from archive metadata. "
            "Expected account.js with account.username."
        )

    def _load_js_array(self, path):
        with open(path, "r", encoding="utf-8") as handle:
            raw = handle.read()

        start = raw.find("[")
        if start == -1:
            raise ValueError(f"Archive file is not a JSON array: {path}")

        payload = raw[start:].strip()
        try:
            parsed = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Could not parse archive JSON in {path}: {exc}") from exc
        if not isinstance(parsed, list):
            raise ValueError(f"Archive data in {path} must be a list")
        return parsed


class Importer:
    def __init__(
        self,
        notion_token,
        x_bearer_token,
        database_id,
        username,
        log_func=None,
        cancel_event=None,
        tweet_id_property=DEFAULT_TWEET_ID_PROPERTY,
        batch_size=DEFAULT_BATCH_SIZE,
        page_limit=DEFAULT_PAGE_LIMIT,
        selection_policy_yaml=None,
        source_mode=SOURCE_MODE_X_API,
        archive_path="",
    ):
        self.notion_token = normalize_api_token(notion_token)
        self.x_bearer_token = normalize_api_token(x_bearer_token)
        self.database_id = database_id.strip()
        self.username = username.strip().lstrip("@")
        self.tweet_id_property = tweet_id_property
        self.batch_size = batch_size
        self.page_limit = page_limit
        self.log = log_func or (lambda msg: None)
        self.cancel_event = cancel_event or Event()
        self.policy = parse_policy_yaml(selection_policy_yaml)
        self.selection_evaluator = SelectionPolicyEvaluator(self.policy.selection)
        self.title_evaluator = TitlePolicyEvaluator(self.policy.title)
        self.source_mode = (source_mode or SOURCE_MODE_X_API).strip()
        self.archive_path = archive_path or ""

        self.notion_headers = {
            "Authorization": f"Bearer {self.notion_token}",
            "Notion-Version": NOTION_VERSION,
            "Content-Type": "application/json",
        }

        self.x_headers = {
            "Authorization": f"Bearer {self.x_bearer_token}",
        }
        self.x_api_hosts = ("api.x.com", "api.twitter.com")
        self.http = requests.Session()
        self.http.headers.update(
            {
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
            }
        )

        self.user_id = None

    def _create_source(self):
        if self.source_mode == SOURCE_MODE_X_API:
            return XApiTweetSource(self)
        if self.source_mode == SOURCE_MODE_X_ARCHIVE:
            return XArchiveTweetSource(self, self.archive_path)
        raise ValueError(f"Unsupported source mode: {self.source_mode}")

    def _x_get(self, path, params=None, timeout=30):
        last_response = None
        for index, host in enumerate(self.x_api_hosts):
            response = self.http.get(
                f"https://{host}{path}",
                headers=self.x_headers,
                params=params,
                timeout=timeout,
            )
            last_response = response
            if response.status_code < 400:
                return response

            has_next_host = index < len(self.x_api_hosts) - 1
            if has_next_host and response.status_code in {403, 404, 410, 451}:
                self.log(
                    f"Warning: X API returned {response.status_code} from {host}; "
                    f"retrying via {self.x_api_hosts[index + 1]}."
                )
                continue

            return response

        return last_response

    def check_cancelled(self):
        if self.cancel_event.is_set():
            raise ImportCancelled("Import cancelled")

    def resolve_user_id(self):
        self.check_cancelled()
        r = self._x_get(f"/2/users/by/username/{self.username}", timeout=30)
        if r.status_code == 403:
            raise RuntimeError(
                "X API returned 403 while resolving username. "
                "Your Bearer token likely lacks required access "
                "(tweet.read and users.read) or the app tier does not allow this endpoint."
            )
        r.raise_for_status()
        payload = r.json()
        user_id = payload["data"]["id"]
        self.log(f"Resolved @{self.username} to user ID {user_id}")
        self.user_id = user_id
        return user_id

    def get_title_property(self):
        self.check_cancelled()
        r = self.http.get(
            f"https://api.notion.com/v1/databases/{self.database_id}",
            headers=self.notion_headers,
            timeout=30,
        )
        r.raise_for_status()
        db = r.json()

        for name, prop in db["properties"].items():
            if prop["type"] == "title":
                return name

        raise RuntimeError("No title property found in Notion database.")

    def fetch_page(self, pagination_token=None):
        self.check_cancelled()
        params = {
            "max_results": max(5, min(self.batch_size, 100)),
            "tweet.fields": "created_at,entities,attachments,referenced_tweets",
            "expansions": "attachments.media_keys",
            "media.fields": "url,preview_image_url",
        }

        if pagination_token:
            params["pagination_token"] = pagination_token

        r = self._x_get(f"/2/users/{self.user_id}/tweets", params=params, timeout=30)
        r.raise_for_status()
        return r.json()

    def fetch_posts_and_replies(self, dt_from=None, dt_to=None):
        posts = []
        replies = []
        next_token = None
        pages_scanned = 0
        total_tweets_seen = 0
        tweets_in_date_range = 0

        while pages_scanned < self.page_limit:
            self.check_cancelled()
            try:
                payload = self.fetch_page(next_token)
            except requests.HTTPError as exc:
                status_code = exc.response.status_code if exc.response is not None else None
                if next_token and status_code == 403:
                    self.log(
                        "Warning: X API returned 403 for a pagination token. "
                        "Stopping pagination and continuing with posts fetched so far."
                    )
                    break
                raise
            pages_scanned += 1

            media_lookup = {}
            for media in payload.get("includes", {}).get("media", []):
                media_lookup[media["media_key"]] = media

            tweets = payload.get("data", [])
            if not tweets:
                break
            total_tweets_seen += len(tweets)

            for tweet in tweets:
                self.check_cancelled()
                in_range = not self.policy.selection.respect_date_range or is_in_date_range(
                    tweet, dt_from, dt_to
                )
                if in_range:
                    tweets_in_date_range += 1

                media_urls = []
                for key in tweet.get("attachments", {}).get("media_keys", []):
                    m = media_lookup.get(key, {})
                    if m.get("url"):
                        media_urls.append(m["url"])
                    elif m.get("preview_image_url"):
                        media_urls.append(m["preview_image_url"])

                tweet["_media_urls"] = media_urls

                if tweet.get("referenced_tweets"):
                    replies.append(tweet)
                elif in_range:
                    posts.append(tweet)

            meta = payload.get("meta", {})
            next_token = meta.get("next_token")
            if not next_token:
                break

            if self.policy.selection.respect_date_range and dt_from:
                oldest_in_page = min(parse_tweet_datetime(t["created_at"]) for t in tweets)
                if oldest_in_page < dt_from:
                    break

        posts = [
            tweet
            for tweet in posts
            if self.selection_evaluator.should_import(
                tweet, clean_tweet_text(tweet.get("text", ""))
            )
        ]

        post_ids = {post["id"] for post in posts}
        replies = [reply for reply in replies if any(
            ref.get("type") == "replied_to" and ref.get("id") in post_ids
            for ref in reply.get("referenced_tweets", [])
        )]

        if self.policy.selection.respect_date_range:
            self.log(
                f"Date filter active: from={dt_from.isoformat() if dt_from else 'none'}, "
                f"to={dt_to.isoformat() if dt_to else 'none'}"
            )
        else:
            self.log("Date filter disabled by policy (selection.respect_date_range=false)")
        self.log(f"Tweets fetched from X: {total_tweets_seen}")
        self.log(f"Tweets in date range: {tweets_in_date_range}")
        self.log(f"Pages scanned: {pages_scanned}")
        self.log(f"Top-level posts in range: {len(posts)}")
        self.log(f"Replies available for selected posts: {len(replies)}")
        if total_tweets_seen > 0 and tweets_in_date_range == 0:
            self.log(
                "Warning: all fetched tweets were outside the selected date range. "
                "Clear From/To fields or widen the range."
            )

        return posts, replies

    def _resolve_short_url(self, url):
        if not url or not self.title_evaluator.should_resolve_url(url):
            return url

        timeout = self.policy.title.url_resolution_timeout_seconds
        max_hops = self.policy.title.url_resolution_max_hops
        self.log(f"Resolving short URL: {url}")

        original_max_redirects = self.http.max_redirects
        self.http.max_redirects = max_hops
        try:
            self.check_cancelled()
            response = self.http.get(
                url,
                timeout=timeout,
                allow_redirects=True,
                stream=True,
            )
            final_url = response.url
            hop_count = len(response.history)
            response.close()
        except TooManyRedirects:
            self.log(
                f"Warning: short URL resolution exceeded max_hops={max_hops}; keeping original URL."
            )
            return url
        except requests.RequestException as exc:
            self.log(f"Warning: could not resolve short URL {url}: {exc}")
            return url
        finally:
            self.http.max_redirects = original_max_redirects

        if final_url and final_url != url:
            self.log(f"Resolved short URL to: {final_url} (hops={hop_count})")
            return final_url

        self.log("Warning: short URL did not redirect; keeping original URL.")
        return url

    def match_studio_links(self, posts, replies):
        self.check_cancelled()
        post_lookup = {post["id"]: post for post in posts}

        for post in posts:
            # Keep URL from the post itself when available.
            selected_url = self.title_evaluator.select_url(post)
            post["studio_url"] = self._resolve_short_url(selected_url)

        for reply in replies:
            self.check_cancelled()
            parent_id = None

            for ref in reply.get("referenced_tweets", []):
                if ref["type"] == "replied_to":
                    parent_id = ref["id"]
                    break

            if not parent_id:
                continue

            if parent_id in post_lookup:
                # Reply URL has priority over post URL when available.
                reply_url = self._resolve_short_url(self.title_evaluator.select_url(reply))
                post_lookup[parent_id]["studio_url"] = self.title_evaluator.pick_studio_url(
                    post_lookup[parent_id].get("studio_url"),
                    reply_url,
                )

        return posts

    def get_existing_tweet_ids(self):
        existing_ids = set()
        next_cursor = None

        while True:
            self.check_cancelled()
            payload = {"page_size": 100}
            if next_cursor:
                payload["start_cursor"] = next_cursor

            r = self.http.post(
                f"https://api.notion.com/v1/databases/{self.database_id}/query",
                headers=self.notion_headers,
                json=payload,
                timeout=30,
            )
            r.raise_for_status()
            data = r.json()

            for row in data.get("results", []):
                props = row.get("properties", {})
                tweet_id_prop = props.get(self.tweet_id_property)
                if not tweet_id_prop:
                    continue

                if tweet_id_prop["type"] == "rich_text":
                    value = "".join(
                        chunk.get("plain_text", "")
                        for chunk in tweet_id_prop.get("rich_text", [])
                    ).strip()
                    if value:
                        existing_ids.add(value)

            if not data.get("has_more"):
                break

            next_cursor = data.get("next_cursor")

        self.log(f"Existing Tweet IDs in Notion: {len(existing_ids)}")
        return existing_ids

    def page_properties(self, title_prop, tweet):
        tweet_id = tweet["id"]
        text = clean_tweet_text(tweet["text"])
        created_at = tweet["created_at"]

        studio_url = tweet.get("studio_url")
        title = self.title_evaluator.studio_name_from_url(studio_url) or self.title_evaluator.fallback_title(text)

        properties = {
            title_prop: {
                "title": [{"text": {"content": title}}]
            },
            "Text": {
                "rich_text": [{"text": {"content": text[:2000]}}]
            },
            "Published": {
                "date": {"start": created_at}
            },
            "Tweet URL": {
                "url": f"https://x.com/{self.username}/status/{tweet_id}"
            },
            self.tweet_id_property: {
                "rich_text": [{"text": {"content": tweet_id}}]
            },
        }

        if studio_url:
            properties["Studio URL"] = {"url": studio_url}

        if tweet["_media_urls"]:
            properties["Images"] = {
                "files": [
                    {
                        "name": f"image_{i+1}",
                        "type": "external",
                        "external": {"url": url},
                    }
                    for i, url in enumerate(tweet["_media_urls"])
                ]
            }

        return title, properties

    def create_page(self, title_prop, tweet):
        self.check_cancelled()
        title, properties = self.page_properties(title_prop, tweet)
        r = self.http.post(
            "https://api.notion.com/v1/pages",
            headers=self.notion_headers,
            json={
                "parent": {"database_id": self.database_id},
                "properties": properties,
            },
            timeout=30,
        )
        r.raise_for_status()
        self.log(f"Imported: {title} ({tweet['id']})")

    def run(self, date_from="", date_to="", dry_run=False):
        # Independent UI and CLI processes must serialize the duplicate check and writes.
        lock_path = f"/tmp/x2notion-import-{os.getuid()}.lock"
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "rb") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise RuntimeError("An x2notion import is already running.") from error
            return self._run_import(date_from, date_to, dry_run)

    def _run_import(self, date_from, date_to, dry_run):
        self.check_cancelled()
        dt_from, dt_to = parse_date_range(date_from, date_to)
        source = self._create_source()
        source.resolve_identity()
        title_prop = self.get_title_property()
        existing_ids = self.get_existing_tweet_ids()

        posts, replies = source.fetch_posts_and_replies(
            dt_from=dt_from,
            dt_to=dt_to,
        )

        posts = self.match_studio_links(posts, replies)

        imported = 0
        skipped = 0
        would_import = 0

        posts.sort(key=lambda t: t["created_at"])

        for post in posts:
            self.check_cancelled()
            if post["id"] in existing_ids:
                skipped += 1
                continue

            if dry_run:
                title, _ = self.page_properties(title_prop, post)
                self.log(f"Would import: {title} ({post['id']})")
                would_import += 1
            else:
                self.create_page(title_prop, post)
                imported += 1
            existing_ids.add(post["id"])

        if dry_run:
            self.log(f"Dry run. Would import: {would_import}, Skipped existing: {skipped}")
        else:
            self.log(f"Done. Imported: {imported}, Skipped existing: {skipped}")
        result = {
            "user_id": self.user_id,
            "imported": imported,
            "skipped": skipped,
        }
        if dry_run:
            result["would_import"] = would_import
        return result

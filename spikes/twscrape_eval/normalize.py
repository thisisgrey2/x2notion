#!/usr/bin/env python3

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


@dataclass
class DateRange:
    dt_from: datetime | None
    dt_to: datetime | None


def parse_date_input(value: str | None, is_end: bool = False) -> datetime | None:
    if not value:
        return None
    value = value.strip()
    if len(value) == 10:
        dt = datetime.strptime(value, "%Y-%m-%d")
        if is_end:
            dt = dt.replace(hour=23, minute=59, second=59)
        return dt.replace(tzinfo=timezone.utc)
    if len(value) == 7:
        year, month = map(int, value.split("-"))
        if is_end:
            if month == 12:
                end = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
            else:
                end = datetime(year, month + 1, 1, tzinfo=timezone.utc)
            return end.replace(hour=0, minute=0, second=0) - timedelta(seconds=1)
        return datetime(year, month, 1, tzinfo=timezone.utc)
    if len(value) == 4:
        year = int(value)
        if is_end:
            return datetime(year, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
        return datetime(year, 1, 1, tzinfo=timezone.utc)
    raise ValueError(f"Unsupported date format: {value}")


from datetime import timedelta


def parse_date_range(date_from: str | None, date_to: str | None) -> DateRange:
    dt_from = parse_date_input(date_from, is_end=False)
    dt_to = parse_date_input(date_to, is_end=True)
    if dt_from and dt_to and dt_from > dt_to:
        raise ValueError("From date must be <= To date")
    return DateRange(dt_from=dt_from, dt_to=dt_to)


def to_plain_dict(tweet: Any) -> dict[str, Any]:
    if tweet is None:
        return {}
    if isinstance(tweet, dict):
        return tweet
    if hasattr(tweet, "dict"):
        try:
            return tweet.dict()
        except Exception:
            pass
    if hasattr(tweet, "model_dump"):
        try:
            return tweet.model_dump()
        except Exception:
            pass
    if hasattr(tweet, "__dict__"):
        raw = dict(tweet.__dict__)
        # Remove private internals if present
        return {k: v for k, v in raw.items() if not k.startswith("_")}
    return {}


def _extract_urls(raw: dict[str, Any]) -> list[str]:
    out: list[str] = []

    entities = raw.get("entities") or {}
    urls = entities.get("urls") or []
    for item in urls:
        if not isinstance(item, dict):
            continue
        value = item.get("expanded_url") or item.get("expandedUrl") or item.get("url")
        if value:
            out.append(str(value))

    links = raw.get("links") or []
    for item in links:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, dict):
            value = item.get("expanded_url") or item.get("expandedUrl") or item.get("url")
            if value:
                out.append(str(value))

    # De-duplicate in order
    seen = set()
    deduped = []
    for url in out:
        if url not in seen:
            seen.add(url)
            deduped.append(url)
    return deduped


def _extract_media_urls(raw: dict[str, Any]) -> list[str]:
    out: list[str] = []

    media = raw.get("media") or raw.get("mediaDetails") or []
    for item in media:
        if not isinstance(item, dict):
            continue
        value = (
            item.get("media_url_https")
            or item.get("media_url")
            or item.get("url")
            or item.get("preview_image_url")
            or item.get("previewImageUrl")
        )
        if value:
            out.append(str(value))

    extended = raw.get("extended_entities") or raw.get("extendedEntities") or {}
    for item in extended.get("media", []) if isinstance(extended, dict) else []:
        if not isinstance(item, dict):
            continue
        value = item.get("media_url_https") or item.get("media_url") or item.get("url")
        if value:
            out.append(str(value))

    # De-duplicate
    seen = set()
    deduped = []
    for url in out:
        if url not in seen:
            seen.add(url)
            deduped.append(url)
    return deduped


def _extract_referenced(raw: dict[str, Any]) -> list[dict[str, str]]:
    refs: list[dict[str, str]] = []

    # API-like shape
    for item in raw.get("referenced_tweets", []) or []:
        if not isinstance(item, dict):
            continue
        rid = item.get("id")
        rtype = item.get("type")
        if rid and rtype:
            refs.append({"id": str(rid), "type": str(rtype)})

    # twscrape-like shape (best effort)
    if raw.get("inReplyToTweetId"):
        refs.append({"id": str(raw["inReplyToTweetId"]), "type": "replied_to"})
    if raw.get("retweetedTweet"):
        rid = raw["retweetedTweet"].get("id") if isinstance(raw["retweetedTweet"], dict) else None
        if rid:
            refs.append({"id": str(rid), "type": "retweeted"})
    if raw.get("quotedTweet"):
        rid = raw["quotedTweet"].get("id") if isinstance(raw["quotedTweet"], dict) else None
        if rid:
            refs.append({"id": str(rid), "type": "quoted"})

    return refs


def _extract_created_at(raw: dict[str, Any]) -> str | None:
    created_at = raw.get("created_at") or raw.get("date")
    if not created_at:
        return None

    if isinstance(created_at, datetime):
        return created_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    value = str(created_at)
    if value.endswith("Z"):
        return value
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    except Exception:
        return value


def normalize_tweet(tweet: Any) -> dict[str, Any]:
    raw = to_plain_dict(tweet)

    tweet_id = raw.get("id") or raw.get("id_str")
    if tweet_id is None:
        tweet_id = raw.get("tweetId")

    text = raw.get("text") or raw.get("rawContent") or ""
    urls = _extract_urls(raw)
    media_urls = _extract_media_urls(raw)

    normalized = {
        "id": str(tweet_id) if tweet_id is not None else "",
        "created_at": _extract_created_at(raw) or "",
        "text": str(text),
        "entities": {"urls": [{"expanded_url": u} for u in urls]},
        "_media_urls": media_urls,
        "referenced_tweets": _extract_referenced(raw),
    }
    return normalized


def is_in_date_range(normalized_tweet: dict[str, Any], date_range: DateRange) -> bool:
    created_at = normalized_tweet.get("created_at")
    if not created_at:
        return False
    try:
        tweet_dt = datetime.fromisoformat(created_at.replace("Z", "+00:00")).astimezone(
            timezone.utc
        )
    except Exception:
        return False

    if date_range.dt_from and tweet_dt < date_range.dt_from:
        return False
    if date_range.dt_to and tweet_dt > date_range.dt_to:
        return False
    return True

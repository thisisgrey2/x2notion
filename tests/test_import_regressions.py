import unittest
from unittest.mock import Mock

from importer import Importer, parse_flexible_date
from notion_utils import extract_notion_database_id
from selection_policy import DEFAULT_SELECTION_POLICY_YAML, validate_policy_yaml


def post(tweet_id, date, text="Creative studio", references=None, url=None):
    return {
        "id": tweet_id,
        "created_at": date,
        "text": text,
        "attachments": {"media_keys": ["a", "b", "c", "d"]},
        "entities": {"urls": [{"expanded_url": url}] if url else []},
        "referenced_tweets": references or [],
    }


def page(tweets, next_token=None):
    return {
        "data": tweets,
        "includes": {"media": [
            {"media_key": key, "url": f"https://images.example/{key}.jpg"}
            for key in "abcd"
        ]},
        "meta": {"next_token": next_token} if next_token else {},
    }


def response(payload):
    result = Mock(status_code=200)
    result.json.return_value = payload
    return result


class ImportRegressionTests(unittest.TestCase):
    def make_importer(self, policy=DEFAULT_SELECTION_POLICY_YAML):
        return Importer("test-notion", "test-x", "test-db", "user", selection_policy_yaml=policy)

    def test_disabled_dates_fetch_all_pages_despite_saved_from_date(self):
        importer = self.make_importer(DEFAULT_SELECTION_POLICY_YAML.replace(
            "respect_date_range: true", "respect_date_range: false"
        ))
        importer.fetch_page = Mock(side_effect=[
            page([post("1", "2024-01-01T00:00:00.000Z")], "older"),
            page([post("2", "2023-01-01T00:00:00.000Z")]),
        ])
        posts, _ = importer.fetch_posts_and_replies(parse_flexible_date("2025"))
        self.assertEqual([p["id"] for p in posts], ["1", "2"])
        self.assertEqual(importer.fetch_page.call_count, 2)

    def test_enabled_dates_still_stop_pagination_and_exclude_older_posts(self):
        importer = self.make_importer()
        importer.fetch_page = Mock(side_effect=[
            page([post("1", "2024-01-15T00:00:00.000Z")], "older"),
            page([post("2", "2023-01-01T00:00:00.000Z")], "unused"),
        ])
        posts, _ = importer.fetch_posts_and_replies(parse_flexible_date("2024"))
        self.assertEqual([p["id"] for p in posts], ["1"])
        self.assertEqual(importer.fetch_page.call_count, 2)

    def test_api_retains_link_reply_after_end_date_but_not_unrelated_replies(self):
        importer = self.make_importer()
        importer.fetch_page = Mock(return_value=page([
            post("reply", "2024-02-01T00:00:00.000Z", references=[
                {"type": "replied_to", "id": "1"}
            ], url="https://artist-example.com"),
            post("unrelated", "2024-02-01T00:00:00.000Z", references=[
                {"type": "replied_to", "id": "other"}
            ]),
            post("1", "2024-01-31T00:00:00.000Z"),
            post("outside", "2024-02-01T00:00:00.000Z"),
        ]))
        posts, replies = importer.fetch_posts_and_replies(
            parse_flexible_date("2024-01"), parse_flexible_date("2024-01", is_end=True)
        )
        self.assertEqual([p["id"] for p in posts], ["1"])
        self.assertEqual([r["id"] for r in replies], ["reply"])
        self.assertEqual(importer.match_studio_links(posts, replies)[0]["studio_url"],
                         "https://artist-example.com")

    def test_invalid_title_regex_is_rejected_during_validation(self):
        with self.assertRaisesRegex(ValueError, "domain_cleanup.split_pattern"):
            validate_policy_yaml(DEFAULT_SELECTION_POLICY_YAML.replace(
                "split_pattern: '[-_]+'", "split_pattern: '['"
            ))

    def test_social_domain_titles_fall_back_to_text(self):
        importer = self.make_importer()
        for domain in ["x.com", "www.twitter.com", "t.co"]:
            with self.subTest(domain=domain):
                self.assertIsNone(importer.title_evaluator.studio_name_from_url(f"https://{domain}/post"))
        self.assertEqual(importer.title_evaluator.studio_name_from_url("https://www.artist-example.com"),
                         "Artist Example")

    def test_url_support_preserves_existing_hosts_and_raw_ids(self):
        database_id = "31c622a50d8180a197b2df16c4ac8b2e"
        for value in [database_id, f"https://app.notion.com/p/{database_id}?source=copy_link",
                      f"https://www.notion.so/Library-{database_id}",
                      f"https://notion.site/Library-{database_id}"]:
            with self.subTest(value=value):
                self.assertEqual(extract_notion_database_id(value), database_id)
        with self.assertRaises(ValueError):
            extract_notion_database_id(f"https://app.notion.com.evil.example/{database_id}")

    def test_full_import_preserves_properties_and_duplicate_skipping(self):
        importer = self.make_importer()
        importer._x_get = Mock(side_effect=[response({"data": {"id": "123"}}), response(page([
            post("new", "2024-01-20T00:00:00.000Z", url="https://artist-example.com"),
            post("existing", "2024-01-10T00:00:00.000Z"),
            post("excluded", "2024-01-01T00:00:00.000Z", text="Studio — excluded post"),
        ]))])
        importer.http = Mock()
        importer.http.get.return_value = response({"properties": {"Tweet": {"type": "title"}}})
        importer.http.post.side_effect = [response({"results": [{"properties": {
            "Tweet ID": {"type": "rich_text", "rich_text": [{"plain_text": "existing"}]}
        }}], "has_more": False}), response({"id": "created-page"})]

        self.assertEqual(importer.run("2024-01", "2024-01"),
                         {"user_id": "123", "imported": 1, "skipped": 1})
        properties = importer.http.post.call_args.kwargs["json"]["properties"]
        self.assertEqual(set(properties), {"Tweet", "Text", "Published", "Tweet URL", "Tweet ID", "Studio URL", "Images"})
        self.assertEqual(properties["Tweet"]["title"][0]["text"]["content"], "Artist Example")
        self.assertEqual(properties["Tweet URL"]["url"], "https://x.com/user/status/new")
        self.assertEqual(len(properties["Images"]["files"]), 4)
        self.assertEqual(importer.http.post.call_count, 2)

    def test_dry_run_previews_new_posts_and_skips_existing_without_writes(self):
        importer = self.make_importer()
        importer._x_get = Mock(side_effect=[response({"data": {"id": "123"}}), response(page([
            post("new", "2026-12-08T12:00:00.000Z", url="https://artist-example.com"),
            post("existing", "2026-12-01T12:00:00.000Z"),
        ]))])
        importer.http = Mock()
        importer.http.get.return_value = response({"properties": {"Tweet": {"type": "title"}}})
        importer.http.post.return_value = response({"results": [{"properties": {
            "Tweet ID": {"type": "rich_text", "rich_text": [{"plain_text": "existing"}]}
        }}], "has_more": False})

        self.assertEqual(importer.run("2026-12-01", "2026-12-08", dry_run=True),
                         {"user_id": "123", "imported": 0, "skipped": 1, "would_import": 1})
        self.assertEqual(importer.http.post.call_count, 1)
        self.assertTrue(importer.http.post.call_args.args[0].endswith("/query"))

    def test_page_creation_uses_text_fallback_for_social_link(self):
        importer = self.make_importer()
        importer.http = Mock()
        tweet = post("1", "2024-01-01T00:00:00.000Z", text="Original studio text")
        tweet["_media_urls"] = [f"https://images.example/{key}.jpg" for key in "abcd"]
        tweet["studio_url"] = "https://x.com/user/status/1/photo/1"
        importer.create_page("Tweet", tweet)
        properties = importer.http.post.call_args.kwargs["json"]["properties"]
        self.assertEqual(properties["Tweet"]["title"][0]["text"]["content"],
                         "Original studio text")

    def test_import_still_creates_new_posts_oldest_first(self):
        importer = self.make_importer()
        source = Mock()
        source.fetch_posts_and_replies.return_value = ([
            post("newest", "2024-02-01T00:00:00.000Z"),
            post("oldest", "2024-01-01T00:00:00.000Z"),
        ], [])
        importer._create_source = Mock(return_value=source)
        importer.get_title_property = Mock(return_value="Tweet")
        importer.get_existing_tweet_ids = Mock(return_value=set())
        importer.create_page = Mock()
        self.assertEqual(importer.run()["imported"], 2)
        self.assertEqual([call.args[1]["id"] for call in importer.create_page.call_args_list],
                         ["oldest", "newest"])


if __name__ == "__main__":
    unittest.main()

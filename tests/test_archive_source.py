import os
import unittest

from importer import (
    SOURCE_MODE_X_ARCHIVE,
    Importer,
    XArchiveTweetSource,
    parse_tweet_datetime,
)

TEST_POLICY_YAML = """
version: 1
selection:
  require_media: false
  media_count_equals: null
  respect_date_range: true
  excluded_prefix_patterns: []
  excluded_text_patterns: []
title_extraction:
  prefer_reply_url: true
  prefer_non_excluded_domain: true
  excluded_domains: [x.com, twitter.com, t.co]
  domain_cleanup:
    strip_www: true
    split_pattern: '[-_]+'
    ampersand_as_and: true
  fallback:
    source: tweet_text
    max_length: 80
  url_resolution:
    enabled: false
    timeout_seconds: 5
    max_hops: 8
    shortener_domains: [t.co]
    only_when_domain_matches_shortener: true
    on_failure: keep_original
"""


FIXTURE_ARCHIVE_DIR = os.path.join(
    os.path.dirname(__file__), "fixtures", "x_archive"
)


class ArchiveSourceTests(unittest.TestCase):
    def _make_importer(self):
        return Importer(
            notion_token="ntn_token",
            x_bearer_token="",
            database_id="db",
            username="",
            source_mode=SOURCE_MODE_X_ARCHIVE,
            archive_path=FIXTURE_ARCHIVE_DIR,
            selection_policy_yaml=TEST_POLICY_YAML,
            log_func=lambda _msg: None,
        )

    def test_archive_source_resolves_username(self):
        importer = self._make_importer()
        source = XArchiveTweetSource(importer, FIXTURE_ARCHIVE_DIR)
        source.resolve_identity()
        self.assertEqual(importer.username, "thisisgrey")

    def test_archive_source_loads_posts_and_replies(self):
        importer = self._make_importer()
        source = XArchiveTweetSource(importer, FIXTURE_ARCHIVE_DIR)
        source.resolve_identity()
        posts, replies = source.fetch_posts_and_replies()

        self.assertEqual(len(posts), 1)
        self.assertEqual(len(replies), 1)
        self.assertEqual(posts[0]["id"], "100")
        self.assertEqual(posts[0]["_media_urls"], ["https://img.example.com/a.jpg"])
        self.assertEqual(replies[0]["id"], "101")
        self.assertEqual(replies[0]["referenced_tweets"][0]["type"], "replied_to")

    def test_archive_source_respects_date_range(self):
        importer = self._make_importer()
        source = XArchiveTweetSource(importer, FIXTURE_ARCHIVE_DIR)
        source.resolve_identity()
        # January selects the parent post, but its February reply supplies its link.
        posts, replies = source.fetch_posts_and_replies(
            dt_from=parse_tweet_datetime("2024-01-01T00:00:00.000Z"),
            dt_to=parse_tweet_datetime("2024-01-31T23:59:59.000Z"),
        )
        self.assertEqual([p["id"] for p in posts], ["100"])
        self.assertEqual([r["id"] for r in replies], ["101"])
        linked = importer.match_studio_links(posts, replies)
        self.assertEqual(linked[0]["studio_url"], "https://buff.ly/abc")


if __name__ == "__main__":
    unittest.main()

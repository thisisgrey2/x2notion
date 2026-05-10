#!/usr/bin/env python3

import unittest

from normalize import is_in_date_range, normalize_tweet, parse_date_range


class NormalizeTests(unittest.TestCase):
    def test_normalize_maps_core_fields(self):
        raw = {
            "id": 123,
            "date": "2022-12-20T10:11:12+00:00",
            "rawContent": "hello",
            "links": [{"url": "https://example.com/a"}],
            "media": [{"url": "https://img.example.com/1.jpg"}],
            "inReplyToTweetId": "999",
        }

        n = normalize_tweet(raw)
        self.assertEqual(n["id"], "123")
        self.assertEqual(n["text"], "hello")
        self.assertTrue(n["created_at"].startswith("2022-12-20T10:11:12"))
        self.assertEqual(n["entities"]["urls"][0]["expanded_url"], "https://example.com/a")
        self.assertEqual(n["_media_urls"], ["https://img.example.com/1.jpg"])
        self.assertEqual(n["referenced_tweets"][0]["type"], "replied_to")

    def test_date_range_filter(self):
        n = {
            "created_at": "2022-12-20T10:11:12.000000Z"
        }
        rng = parse_date_range("2022", "2022")
        self.assertTrue(is_in_date_range(n, rng))

        rng2 = parse_date_range("2023", "2023")
        self.assertFalse(is_in_date_range(n, rng2))


if __name__ == "__main__":
    unittest.main()

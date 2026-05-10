import unittest

from selection_policy import (
    DEFAULT_SELECTION_POLICY_YAML,
    SelectionPolicyEvaluator,
    TitlePolicyEvaluator,
    parse_policy_yaml,
)


class SelectionPolicyTests(unittest.TestCase):
    def test_default_policy_parses(self):
        policy = parse_policy_yaml(DEFAULT_SELECTION_POLICY_YAML)
        self.assertEqual(policy.version, 1)
        self.assertTrue(policy.selection.require_media)
        self.assertEqual(policy.selection.media_count_equals, 4)
        self.assertTrue(policy.title.prefer_reply_url)
        self.assertTrue(policy.title.url_resolution_enabled)

    def test_invalid_yaml_reports_error(self):
        with self.assertRaises(ValueError):
            parse_policy_yaml("version: [")

    def test_invalid_url_resolution_validation(self):
        with self.assertRaises(ValueError):
            parse_policy_yaml(
                """
version: 1
selection:
  require_media: true
  media_count_equals: 4
  respect_date_range: true
  excluded_prefix_patterns: []
  excluded_text_patterns: []
title_extraction:
  prefer_reply_url: true
  prefer_non_excluded_domain: true
  excluded_domains: []
  domain_cleanup:
    strip_www: true
    split_pattern: '[-_]+'
    ampersand_as_and: true
  fallback:
    source: tweet_text
    max_length: 80
  url_resolution:
    enabled: true
    timeout_seconds: 5
    max_hops: 0
    shortener_domains: [buff.ly]
    only_when_domain_matches_shortener: true
    on_failure: keep_original
"""
            )

    def test_selection_respects_media_and_prefix_rule(self):
        policy = parse_policy_yaml(DEFAULT_SELECTION_POLICY_YAML)
        evaluator = SelectionPolicyEvaluator(policy.selection)
        self.assertFalse(evaluator.should_import({"_media_urls": []}, "text"))
        self.assertFalse(evaluator.should_import({"_media_urls": ["1", "2"]}, "clean title"))
        self.assertFalse(evaluator.should_import({"_media_urls": ["x"]}, "user — hello"))
        self.assertTrue(
            evaluator.should_import({"_media_urls": ["1", "2", "3", "4"]}, "clean title")
        )

    def test_title_selection_prefers_non_excluded(self):
        policy = parse_policy_yaml(DEFAULT_SELECTION_POLICY_YAML)
        evaluator = TitlePolicyEvaluator(policy.title)
        tweet = {
            "entities": {
                "urls": [
                    {"expanded_url": "https://x.com/foo"},
                    {"expanded_url": "https://artist-example.com/work"},
                ]
            }
        }
        self.assertEqual(evaluator.select_url(tweet), "https://artist-example.com/work")


if __name__ == "__main__":
    unittest.main()

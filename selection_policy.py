#!/usr/bin/env python3

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

try:
    import yaml
    from yaml import MarkedYAMLError
except ImportError as exc:  # pragma: no cover - dependency wiring
    raise RuntimeError(
        "PyYAML is required. Install dependencies with: pip install -r requirements.txt"
    ) from exc

_DEFAULT_EXCLUDED_DOMAINS = ["x.com", "twitter.com", "t.co"]
_DEFAULT_SHORTENER_DOMAINS = [
    "t.co",
    "buff.ly",
    "bit.ly",
    "tinyurl.com",
    "ow.ly",
    "goo.gl",
    "is.gd",
    "rebrand.ly",
    "shorturl.at",
]
_DEFAULT_PREFIX_PATTERN = r"^[A-Za-zÀ-ÿ0-9_]+(?:\s+[A-Za-zÀ-ÿ0-9_]+)?\s+—\s+"

DEFAULT_SELECTION_POLICY_YAML = """# x2notion Import Policy (v1)
# Safe edit guide:
# - Change values, but keep key names.
# - Patterns are Python regular expressions.
# - After editing, click "Validate" in the app before running import.
# - You can copy this whole block into an LLM and ask it to adjust the rules.
version: 1

selection:
  # Import tweets only when at least one media URL is present.
  require_media: true
  # Import only tweets with exactly this many media items.
  media_count_equals: 4

  # If false, date_from/date_to are ignored even when provided.
  respect_date_range: true

  # Exclude tweets when text starts with one of these patterns.
  excluded_prefix_patterns:
    - '^[A-Za-zÀ-ÿ0-9_]+(?:\\s+[A-Za-zÀ-ÿ0-9_]+)?\\s+—\\s+'

  # Exclude tweets when text matches anywhere in content.
  excluded_text_patterns: []

title_extraction:
  # If a reply to this tweet contains a URL, prefer it over post URL.
  prefer_reply_url: true

  # Prefer URLs whose domain is not in excluded_domains.
  prefer_non_excluded_domain: true

  # Domains treated as "internal/social" and de-prioritized.
  excluded_domains:
    - x.com
    - twitter.com
    - t.co

  domain_cleanup:
    # "www.artist.com" -> "artist.com"
    strip_www: true
    # "my-studio_name.com" -> "My Studio Name"
    split_pattern: '[-_]+'
    ampersand_as_and: true

  fallback:
    # Fallback title source when no domain-derived title is available.
    source: tweet_text
    max_length: 80

  url_resolution:
    # Resolve short links (e.g. buff.ly, bit.ly) to final destination URL.
    enabled: true
    timeout_seconds: 5
    max_hops: 8
    shortener_domains:
      - t.co
      - buff.ly
      - bit.ly
      - tinyurl.com
      - ow.ly
      - goo.gl
      - is.gd
      - rebrand.ly
      - shorturl.at
    # If true, only unshorten URLs from shortener_domains.
    only_when_domain_matches_shortener: true
    # keep_original = keep short URL when unshortening fails.
    on_failure: keep_original
"""


@dataclass(frozen=True)
class SelectionPolicy:
    require_media: bool
    media_count_equals: int | None
    respect_date_range: bool
    excluded_prefix_patterns: tuple[str, ...]
    excluded_text_patterns: tuple[str, ...]


@dataclass(frozen=True)
class TitlePolicy:
    prefer_reply_url: bool
    prefer_non_excluded_domain: bool
    excluded_domains: tuple[str, ...]
    strip_www: bool
    split_pattern: str
    ampersand_as_and: bool
    fallback_source: str
    fallback_max_length: int
    url_resolution_enabled: bool
    url_resolution_timeout_seconds: int
    url_resolution_max_hops: int
    url_resolution_shortener_domains: tuple[str, ...]
    url_resolution_only_when_domain_matches_shortener: bool
    url_resolution_on_failure: str


@dataclass(frozen=True)
class ImportPolicy:
    version: int
    selection: SelectionPolicy
    title: TitlePolicy


class SelectionPolicyEvaluator:
    def __init__(self, selection_policy: SelectionPolicy):
        self.policy = selection_policy
        self._prefix_compiled = [re.compile(p) for p in selection_policy.excluded_prefix_patterns]
        self._text_compiled = [re.compile(p) for p in selection_policy.excluded_text_patterns]

    def should_import(self, tweet: dict[str, Any], cleaned_text: str) -> bool:
        media_count = len(tweet.get("_media_urls") or [])
        if self.policy.require_media and media_count == 0:
            return False
        if self.policy.media_count_equals is not None and media_count != self.policy.media_count_equals:
            return False

        for pattern in self._prefix_compiled:
            if pattern.match(cleaned_text):
                return False

        for pattern in self._text_compiled:
            if pattern.search(cleaned_text):
                return False

        return True


class TitlePolicyEvaluator:
    def __init__(self, title_policy: TitlePolicy):
        self.policy = title_policy
        self._split_regex = re.compile(self.policy.split_pattern)

    def select_url(self, tweet: dict[str, Any]) -> str | None:
        urls = tweet.get("entities", {}).get("urls", [])
        candidates = [self._normalize_url(item.get("expanded_url")) for item in urls if item.get("expanded_url")]
        candidates = [url for url in candidates if url]
        if not candidates:
            return None

        if self.policy.prefer_non_excluded_domain:
            for url in candidates:
                if self._domain_for_compare(url) not in self.policy.excluded_domains:
                    return url
        return candidates[0]

    def pick_studio_url(self, post_url: str | None, reply_url: str | None) -> str | None:
        if self.policy.prefer_reply_url and reply_url:
            return reply_url
        return post_url or reply_url

    def studio_name_from_url(self, url: str | None) -> str | None:
        if not url:
            return None
        if self._domain_for_compare(url) in self.policy.excluded_domains:
            return None
        domain = urlparse(url).netloc.lower()
        if self.policy.strip_www:
            domain = domain.replace("www.", "")

        stem = domain.split(".")[0]
        if self.policy.ampersand_as_and:
            stem = stem.replace("&", " and ")
        parts = self._split_regex.split(stem)
        title = " ".join(part.title() for part in parts if part).strip()
        return title or None

    def fallback_title(self, text: str) -> str:
        if self.policy.fallback_source == "tweet_text":
            return text[: self.policy.fallback_max_length]
        return text[: self.policy.fallback_max_length]

    def _domain_for_compare(self, url: str) -> str:
        domain = urlparse(url).netloc.lower()
        if self.policy.strip_www:
            domain = domain.replace("www.", "")
        return domain

    def should_resolve_url(self, url: str | None) -> bool:
        if not url or not self.policy.url_resolution_enabled:
            return False
        if not self.policy.url_resolution_only_when_domain_matches_shortener:
            return True
        return self._domain_for_compare(url) in self.policy.url_resolution_shortener_domains

    def _normalize_url(self, url: str | None) -> str | None:
        if not url:
            return None
        return str(url).strip()


def parse_policy_yaml(selection_policy_yaml: str | None) -> ImportPolicy:
    source = selection_policy_yaml if selection_policy_yaml and selection_policy_yaml.strip() else DEFAULT_SELECTION_POLICY_YAML
    try:
        raw = yaml.safe_load(source)
    except MarkedYAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        if mark:
            raise ValueError(f"YAML parse error at line {mark.line + 1}, column {mark.column + 1}: {exc.problem}") from exc
        raise ValueError(f"YAML parse error: {exc}") from exc

    if not isinstance(raw, dict):
        raise ValueError("Policy root must be a YAML mapping/object.")

    version = _as_int(raw.get("version"), "version")
    if version != 1:
        raise ValueError("Unsupported policy version. Expected version: 1")

    selection_raw = _as_dict(raw.get("selection"), "selection")
    title_raw = _as_dict(raw.get("title_extraction"), "title_extraction")
    cleanup_raw = _as_dict(title_raw.get("domain_cleanup"), "title_extraction.domain_cleanup")
    fallback_raw = _as_dict(title_raw.get("fallback"), "title_extraction.fallback")
    url_resolution_raw = _as_dict(
        title_raw.get("url_resolution", {}),
        "title_extraction.url_resolution",
    )

    selection = SelectionPolicy(
        require_media=_as_bool(selection_raw.get("require_media"), "selection.require_media"),
        media_count_equals=_as_optional_int(
            selection_raw.get("media_count_equals", 4),
            "selection.media_count_equals",
        ),
        respect_date_range=_as_bool(
            selection_raw.get("respect_date_range", True),
            "selection.respect_date_range",
        ),
        excluded_prefix_patterns=_as_pattern_list(
            selection_raw.get("excluded_prefix_patterns", [_DEFAULT_PREFIX_PATTERN]),
            "selection.excluded_prefix_patterns",
        ),
        excluded_text_patterns=_as_pattern_list(
            selection_raw.get("excluded_text_patterns", []),
            "selection.excluded_text_patterns",
        ),
    )

    title = TitlePolicy(
        prefer_reply_url=_as_bool(
            title_raw.get("prefer_reply_url", True),
            "title_extraction.prefer_reply_url",
        ),
        prefer_non_excluded_domain=_as_bool(
            title_raw.get("prefer_non_excluded_domain", True),
            "title_extraction.prefer_non_excluded_domain",
        ),
        excluded_domains=tuple(
            d.lower().replace("www.", "")
            for d in _as_str_list(
                title_raw.get("excluded_domains", list(_DEFAULT_EXCLUDED_DOMAINS)),
                "title_extraction.excluded_domains",
            )
        ),
        strip_www=_as_bool(
            cleanup_raw.get("strip_www", True), "title_extraction.domain_cleanup.strip_www"
        ),
        split_pattern=_as_str(
            cleanup_raw.get("split_pattern", "[-_]+"),
            "title_extraction.domain_cleanup.split_pattern",
        ),
        ampersand_as_and=_as_bool(
            cleanup_raw.get("ampersand_as_and", True),
            "title_extraction.domain_cleanup.ampersand_as_and",
        ),
        fallback_source=_as_str(
            fallback_raw.get("source", "tweet_text"),
            "title_extraction.fallback.source",
        ),
        fallback_max_length=_as_int(
            fallback_raw.get("max_length", 80),
            "title_extraction.fallback.max_length",
        ),
        url_resolution_enabled=_as_bool(
            url_resolution_raw.get("enabled", True),
            "title_extraction.url_resolution.enabled",
        ),
        url_resolution_timeout_seconds=_as_int(
            url_resolution_raw.get("timeout_seconds", 5),
            "title_extraction.url_resolution.timeout_seconds",
        ),
        url_resolution_max_hops=_as_int(
            url_resolution_raw.get("max_hops", 8),
            "title_extraction.url_resolution.max_hops",
        ),
        url_resolution_shortener_domains=tuple(
            d.lower().replace("www.", "")
            for d in _as_str_list(
                url_resolution_raw.get("shortener_domains", list(_DEFAULT_SHORTENER_DOMAINS)),
                "title_extraction.url_resolution.shortener_domains",
            )
        ),
        url_resolution_only_when_domain_matches_shortener=_as_bool(
            url_resolution_raw.get("only_when_domain_matches_shortener", True),
            "title_extraction.url_resolution.only_when_domain_matches_shortener",
        ),
        url_resolution_on_failure=_as_str(
            url_resolution_raw.get("on_failure", "keep_original"),
            "title_extraction.url_resolution.on_failure",
        ),
    )

    try:
        re.compile(title.split_pattern)
    except re.error as exc:
        raise ValueError(
            f"title_extraction.domain_cleanup.split_pattern contains invalid regex: {exc}"
        ) from exc

    if title.fallback_source not in {"tweet_text"}:
        raise ValueError("title_extraction.fallback.source must be 'tweet_text'")
    if title.fallback_max_length < 1 or title.fallback_max_length > 500:
        raise ValueError("title_extraction.fallback.max_length must be between 1 and 500")
    if title.url_resolution_timeout_seconds < 1 or title.url_resolution_timeout_seconds > 30:
        raise ValueError("title_extraction.url_resolution.timeout_seconds must be between 1 and 30")
    if title.url_resolution_max_hops < 1 or title.url_resolution_max_hops > 20:
        raise ValueError("title_extraction.url_resolution.max_hops must be between 1 and 20")
    if title.url_resolution_on_failure not in {"keep_original"}:
        raise ValueError("title_extraction.url_resolution.on_failure must be 'keep_original'")
    if selection.media_count_equals is not None and (
        selection.media_count_equals < 1 or selection.media_count_equals > 10
    ):
        raise ValueError("selection.media_count_equals must be between 1 and 10")

    return ImportPolicy(version=version, selection=selection, title=title)


def validate_policy_yaml(selection_policy_yaml: str | None) -> dict[str, Any]:
    policy = parse_policy_yaml(selection_policy_yaml)
    return {
        "version": policy.version,
        "selection": {
            "require_media": policy.selection.require_media,
            "media_count_equals": policy.selection.media_count_equals,
            "respect_date_range": policy.selection.respect_date_range,
            "excluded_prefix_patterns": list(policy.selection.excluded_prefix_patterns),
            "excluded_text_patterns": list(policy.selection.excluded_text_patterns),
        },
        "title_extraction": {
            "prefer_reply_url": policy.title.prefer_reply_url,
            "prefer_non_excluded_domain": policy.title.prefer_non_excluded_domain,
            "excluded_domains": list(policy.title.excluded_domains),
            "fallback": {
                "source": policy.title.fallback_source,
                "max_length": policy.title.fallback_max_length,
            },
            "url_resolution": {
                "enabled": policy.title.url_resolution_enabled,
                "timeout_seconds": policy.title.url_resolution_timeout_seconds,
                "max_hops": policy.title.url_resolution_max_hops,
                "shortener_domains": list(policy.title.url_resolution_shortener_domains),
                "only_when_domain_matches_shortener": policy.title.url_resolution_only_when_domain_matches_shortener,
                "on_failure": policy.title.url_resolution_on_failure,
            },
        },
    }


def _as_dict(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{path} must be an object")
    return value


def _as_bool(value: Any, path: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{path} must be true or false")
    return value


def _as_str(value: Any, path: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{path} must be a string")
    return value


def _as_int(value: Any, path: str) -> int:
    if not isinstance(value, int):
        raise ValueError(f"{path} must be an integer")
    return value


def _as_optional_int(value: Any, path: str) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int):
        raise ValueError(f"{path} must be an integer or null")
    return value


def _as_str_list(value: Any, path: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{path} must be a list of strings")
    return tuple(value)


def _as_pattern_list(value: Any, path: str) -> tuple[str, ...]:
    patterns = _as_str_list(value, path)
    for pattern in patterns:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"{path} contains invalid regex '{pattern}': {exc}") from exc
    return patterns

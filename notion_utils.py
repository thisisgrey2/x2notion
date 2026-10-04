#!/usr/bin/env python3

import re
from urllib.parse import parse_qs, urlparse

NOTION_HOSTS = {"notion.so", "www.notion.so", "notion.site", "www.notion.site", "app.notion.com"}
INVALID_URL_MESSAGE = (
    "Invalid Notion database URL. Open your database in Notion and paste that URL."
)
UUID_PATTERN = (
    r"(?<![0-9a-fA-F])"
    r"([0-9a-fA-F]{32}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})"
    r"(?![0-9a-fA-F])"
)


def normalize_notion_id(raw_value):
    value = raw_value.replace("-", "").strip().lower()
    if re.fullmatch(r"[0-9a-f]{32}", value):
        return value
    return None


def extract_notion_database_id(database_url):
    candidates = extract_notion_database_id_candidates(database_url)
    if candidates:
        return candidates[0]
    raise ValueError(INVALID_URL_MESSAGE)


def extract_notion_database_id_candidates(database_url):
    if not database_url:
        raise ValueError(INVALID_URL_MESSAGE)

    raw = database_url.strip()

    # Backward-compatible: allow raw database IDs in the same field.
    direct_id = normalize_notion_id(raw)
    if direct_id:
        return [direct_id]

    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or parsed.netloc.lower() not in NOTION_HOSTS:
        raise ValueError(INVALID_URL_MESSAGE)

    candidates = []

    def push(value):
        if value and value not in candidates:
            candidates.append(value)

    # Prefer the last ID in URL path. Notion DB URLs are typically:
    # /workspace/Some-Database-<database_id>
    path_candidates = [
        normalize_notion_id(match.group(1))
        for match in re.finditer(UUID_PATTERN, parsed.path)
    ]
    path_candidates = [value for value in path_candidates if value]
    if path_candidates:
        for value in reversed(path_candidates):
            push(value)

    # Explicit query params can contain DB/view IDs.
    query = parse_qs(parsed.query)
    for key in ("database_id", "id", "v"):
        if key in query:
            for value in query[key]:
                normalized = normalize_notion_id(value)
                push(normalized)

    # Last fallback for uncommon URL forms.
    for source in (parsed.query, parsed.fragment):
        fallback_candidates = [
            normalize_notion_id(match.group(1))
            for match in re.finditer(UUID_PATTERN, source)
        ]
        fallback_candidates = [value for value in fallback_candidates if value]
        if fallback_candidates:
            for value in reversed(fallback_candidates):
                push(value)

    if not candidates:
        raise ValueError(INVALID_URL_MESSAGE)

    return candidates

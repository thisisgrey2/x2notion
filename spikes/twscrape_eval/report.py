#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate twscrape feasibility report")
    parser.add_argument(
        "--out-dir",
        default="spikes/twscrape_eval/out",
        help="Directory containing raw.jsonl / normalized.jsonl / fetch_summary.json",
    )
    return parser.parse_args()


def _read_jsonl(path: Path):
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        rows.append(json.loads(line))
    return rows


def _is_reply(tweet: dict) -> bool:
    refs = tweet.get("referenced_tweets") or []
    return any(item.get("type") == "replied_to" for item in refs if isinstance(item, dict))


def generate_report(out_dir: Path) -> str:
    raw_rows = _read_jsonl(out_dir / "raw.jsonl")
    norm_rows = _read_jsonl(out_dir / "normalized.jsonl")

    summary_path = out_dir / "fetch_summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else {}

    total = len(norm_rows)
    replies = sum(1 for row in norm_rows if _is_reply(row))
    top_level = total - replies

    media_counts = Counter(len(row.get("_media_urls") or []) for row in norm_rows)
    four_images = media_counts.get(4, 0)

    urls_present = sum(
        1
        for row in norm_rows
        if (row.get("entities") or {}).get("urls")
    )
    media_present = sum(1 for row in norm_rows if row.get("_media_urls"))

    known_id = summary.get("known_id") or ""
    found_known = bool(summary.get("found_known_id"))

    lines = [
        "# twscrape Feasibility Report",
        "",
        "## Summary",
        f"- Username: `{summary.get('username', 'unknown')}`",
        f"- Date range: `{summary.get('date_from', '')}` -> `{summary.get('date_to', '')}`",
        f"- Raw fetched (pre-date-filter): **{summary.get('fetched_total', len(raw_rows))}**",
        f"- In date range (normalized): **{summary.get('kept_in_date_range', total)}**",
        "",
        "## Retrieval Checks",
        f"- Known tweet ID checked: `{known_id or 'not provided'}`",
        f"- Known tweet found: **{found_known}**",
        "",
        "## Import Compatibility",
        f"- Top-level tweets: **{top_level}**",
        f"- Replies: **{replies}**",
        f"- Tweets with 4 images: **{four_images}**",
        f"- Tweets with at least one URL: **{urls_present}**",
        f"- Tweets with at least one media URL: **{media_present}**",
        "",
        "## Media Count Distribution",
    ]

    if media_counts:
        for count in sorted(media_counts):
            lines.append(f"- `{count}` images: {media_counts[count]}")
    else:
        lines.append("- No normalized rows")

    lines.extend(
        [
            "",
            "## Notes / Failures",
            "- If this report shows 0 rows in range, verify date range or account access state.",
            "- If known tweet is missing but exists on X, check twscrape auth/session quality.",
            "",
            "## Decision",
            "- Mark one: `Go` / `Go with guardrails` / `No-Go`",
        ]
    )

    return "\n".join(lines) + "\n"


def main() -> None:
    args = _parse_args()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    report_text = generate_report(out_dir)
    report_path = out_dir / "report.md"
    report_path.write_text(report_text, encoding="utf-8")
    print(f"Report written: {report_path}")


if __name__ == "__main__":
    main()

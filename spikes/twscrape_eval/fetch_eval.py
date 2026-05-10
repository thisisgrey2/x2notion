#!/usr/bin/env python3

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from normalize import is_in_date_range, normalize_tweet, parse_date_range, to_plain_dict


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Fetch tweets with twscrape for feasibility eval")
    parser.add_argument("--username", required=True, help="X username, with or without @")
    parser.add_argument(
        "--db",
        default="spikes/twscrape_eval/accounts.db",
        help="Path to twscrape accounts DB file",
    )
    parser.add_argument("--from", dest="date_from", default="", help="YYYY or YYYY-MM or YYYY-MM-DD")
    parser.add_argument("--to", dest="date_to", default="", help="YYYY or YYYY-MM or YYYY-MM-DD")
    parser.add_argument("--known-id", default="", help="Known tweet ID to check in output")
    parser.add_argument("--limit", type=int, default=5000, help="Max tweets to collect before filtering")
    parser.add_argument(
        "--out-dir",
        default="spikes/twscrape_eval/out",
        help="Output directory for raw/normalized/report files",
    )
    return parser.parse_args()


async def _iter_user_tweets(api: Any, username: str, limit: int):
    normalized_username = username.lstrip("@")

    # Compatibility across twscrape versions.
    if hasattr(api, "user_tweets"):
        agen = api.user_tweets(normalized_username, limit=limit)
    elif hasattr(api, "user_tweets_and_replies"):
        agen = api.user_tweets_and_replies(normalized_username, limit=limit)
    elif hasattr(api, "search"):
        agen = api.search(f"from:{normalized_username}", limit=limit)
    else:
        raise RuntimeError(
            "Could not find a supported tweet iterator on twscrape.API "
            "(expected user_tweets, user_tweets_and_replies, or search)."
        )

    async for tweet in agen:
        yield tweet


async def _run(args: argparse.Namespace) -> dict[str, Any]:
    try:
        from twscrape import API  # type: ignore
    except Exception as exc:  # pragma: no cover
        raise RuntimeError(
            "twscrape is not installed. Create spike venv and install requirements first."
        ) from exc

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_path = out_dir / "raw.jsonl"
    normalized_path = out_dir / "normalized.jsonl"

    date_range = parse_date_range(args.date_from, args.date_to)

    api = API(args.db)

    fetched = 0
    kept = 0
    found_known = False

    with raw_path.open("w", encoding="utf-8") as raw_file, normalized_path.open(
        "w", encoding="utf-8"
    ) as norm_file:
        async for tweet in _iter_user_tweets(api, args.username, args.limit):
            fetched += 1
            raw = to_plain_dict(tweet)
            normalized = normalize_tweet(raw)

            raw_file.write(json.dumps(raw, ensure_ascii=False) + "\n")

            if is_in_date_range(normalized, date_range):
                kept += 1
                norm_file.write(json.dumps(normalized, ensure_ascii=False) + "\n")
                if args.known_id and normalized.get("id") == args.known_id:
                    found_known = True

    summary = {
        "db": args.db,
        "username": args.username.lstrip("@"),
        "date_from": args.date_from,
        "date_to": args.date_to,
        "known_id": args.known_id,
        "fetched_total": fetched,
        "kept_in_date_range": kept,
        "found_known_id": found_known,
        "raw_jsonl": str(raw_path),
        "normalized_jsonl": str(normalized_path),
    }

    summary_path = out_dir / "fetch_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    return summary


def main() -> None:
    args = _parse_args()
    summary = asyncio.run(_run(args))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()

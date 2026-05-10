# twscrape Feasibility Spike (Isolated)

This spike evaluates whether `twscrape` can fetch older tweets (e.g. 2022) and whether tweet data can be normalized to the current importer-compatible shape.

This folder is intentionally isolated from the production app/runtime.

## What this does
- Fetch tweets for a username using `twscrape`
- Write raw records to `out/raw.jsonl`
- Normalize to importer-like records in `out/normalized.jsonl`
- Generate summary in `out/fetch_summary.json`
- Generate feasibility report in `out/report.md`

## Normalized fields
Each normalized row contains:
- `id`
- `created_at`
- `text`
- `entities.urls[].expanded_url`
- `_media_urls`
- `referenced_tweets`

## Setup (spike-only)
```bash
cd /path/to/x2notion
./.venv312/bin/python -m venv .venv-twscrape312
source .venv-twscrape312/bin/activate
pip install git+https://github.com/vladkens/twscrape.git 'pydantic>=2.7.0'
```

## Auth/account prerequisite
`twscrape` requires authenticated account/session setup. Configure that in your spike venv before running fetch.

## Run fetch evaluation
```bash
python spikes/twscrape_eval/fetch_eval.py \
  --db spikes/twscrape_eval/accounts.db \
  --username thisisgrey \
  --from 2022-01-01 \
  --to 2022-12-31 \
  --known-id 1605548805595824129 \
  --limit 10000
```

## Generate report
```bash
python spikes/twscrape_eval/report.py
```

## Output files
- `spikes/twscrape_eval/out/raw.jsonl`
- `spikes/twscrape_eval/out/normalized.jsonl`
- `spikes/twscrape_eval/out/fetch_summary.json`
- `spikes/twscrape_eval/out/report.md`

## Repeatability check (run 3 times)
Run fetch + report three times and compare:
- `fetched_total`
- `kept_in_date_range`
- known ID presence
- media distribution (especially 4-image count)

## Smoke tests (spike-only)
```bash
PYTHONPATH=spikes/twscrape_eval python -m unittest spikes/twscrape_eval/tests/test_normalize.py
```

# The ledger

`forecasts.jsonl` holds every forecast this bot has made for real, one JSON object per line, in the order they were made. It does not exist until the first real run. A dry run writes to `out/dry-run/ledger.jsonl`, which is never committed.

Lines are only ever added. Each line carries `prev`, the sha256 of the line before it, so changing, removing or reordering a line breaks the chain. `uv run forecast-bot ledger verify` checks it, and CI runs that on every pull request.

## A forecast line

Written before anything is posted.

| Field | Meaning |
|---|---|
| `kind` | `forecast` |
| `platform` | `metaculus` or `forecastbench` |
| `question_id` | The platform's id. For ForecastBench, `source:id` |
| `resolution_date` | The date the forecast is for, on ForecastBench dataset questions; otherwise null |
| `question_text_sha256` | Hash of the question as asked, so the wording is pinned |
| `probability` | The forecast, inside the band 0.02 to 0.98 |
| `model` | The model that gave it |
| `sources` | The public pages read for it: `url`, `title`, `retrieved_at`. Never empty |
| `created_at` | UTC time the line was written |
| `method_version` | The method in force (`src/forecast_bot/config.py`) |
| `community_prediction` | The platform's own number at that moment, where it showed one |
| `dry_run`, `run_id`, `entry_id`, `schema`, `prev` | Housekeeping |

## A posted line

`kind: posted`, with `forecast_entry_id`, `posted_at` and `via`. Once a question has one, the ledger accepts nothing more for that question: a posted forecast is never rewritten.

## Outcomes

`resolutions.jsonl`, when it exists, holds one outcome per line: `platform`, `question_id`, `resolution_date`, `outcome` (0 or 1) and `source_url`, the public page the outcome was read from. `uv run forecast-bot score` reads both files.

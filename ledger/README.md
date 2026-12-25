# The ledger

`forecasts.jsonl` holds every forecast this bot has made for real, one JSON object per line, in the order they were made. It does not exist until the first real run. A dry run writes to `out/dry-run/ledger.jsonl`, which is never committed.

Lines are only ever added. Two checks hold that, and they catch different things.

- **The chain.** Each line carries `prev`, the sha256 of the line before it. `uv run forecast-bot ledger verify` fails when a line was edited, taken out of the middle or moved. On its own it does **not** notice lines cut off the end, or a whole file written again with a fresh chain: the chain only agrees with itself.
- **The earlier copy.** `uv run forecast-bot ledger check-append --base <earlier copy>` fails unless the earlier copy is, byte for byte, the start of the file. CI runs it on every pull request against the base branch's ledger, and the workflow job that proposes new lines runs it against the default branch before it pushes.

What neither check can do: stop someone who is allowed to push to the default branch from replacing the file there. Three things outside this repository's control would show it: git's own history, the ledger head (the hash of the last line) that every run prints in its public log, and the platform's own record of what was posted and when.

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
| `model` | The model the route says answered, which can differ from the one asked for |
| `sources` | The public pages read for it: `url`, `title`, `retrieved_at`. Never empty |
| `created_at` | UTC time the line was written |
| `method_version` | The method in force (`src/forecast_bot/config.py`) |
| `community_prediction` | Metaculus: the community prediction shown when the forecast was made. ForecastBench market questions: the market's value when the question set was frozen, about 10 days before the forecast due date, which is not a price at forecast time and is also shown to the model. Otherwise null |
| `resolves_by` | The date the question itself says it closes or resolves, as `YYYY-MM-DD`: on Metaculus the scheduled resolution date (the close date when there is none), on a ForecastBench market question the market's close date. Null when the question does not say. The scorer uses it to tell which forecasts are due |
| `dry_run`, `run_id`, `entry_id`, `schema`, `prev` | Housekeeping |

## A posted line

`kind: posted`, with `forecast_entry_id`, `posted_at` and `via`. Once a question has one, the ledger accepts nothing more for that question: a posted forecast is never rewritten.

On Metaculus the posted line is written as soon as the prediction is accepted, before the comment is sent, so a forecast that is live is always recorded. If a forecast is seen on Metaculus with no posted line (the run died between the two), `uv run forecast-bot ledger mark-posted --question-id <id> --probability <as shown> --posted-at <UTC time>` records it, and refuses if the number does not match the ledger. `uv run forecast-bot forecastbench mark-posted` does the same for an uploaded forecast set: it checks every forecast in the file against the ledger first and then marks all of them or none. Either way the new lines are committed on a branch named `ledger/run-posted-<id or due date>` and reach the default branch through a pull request.

## Outcomes

`resolutions.jsonl`, when it exists, holds one outcome per line: `platform`, `question_id`, `resolution_date`, `outcome` (0 or 1) and `source_url`, the public page the outcome was read from. `uv run forecast-bot score` reads both files. It says how many forecasts had no outcome. A forecast is due when it has an outcome, or when its `resolution_date` or `resolves_by` is today or earlier; when more than 10% of the due forecasts have no outcome it gives no skill figure, because a score over only the outcomes someone typed in can flatter.

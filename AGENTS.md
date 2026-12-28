# AGENTS.md

<!-- north-star:start -->
## North Star: none is set yet

This repository has no North Star. [`docs/NORTH_STAR.md`](docs/NORTH_STAR.md) holds a proposal for Krish, with one candidate number and why.

- Only Krish sets it. Until he does, do not treat the proposal as the number, and do not write a state line as if it were measured.
- Read `NOW.md` for where the repository stands and its one next step.
- When he sets it, this block is rewritten to state it, and [the harness contract](https://github.com/krishanraja/ai-harness/blob/main/contract/north-star-metric.md) applies from then.
<!-- north-star:end -->

Read `NOW.md` first, then `README.md`. Before a session that changed the repository ends, write `now-notes/YYYY-MM-DD-<slug>.md` with `Status:`, `Next:` and a dated North Star check line; never edit `NOW.md` on a branch, except in a closeout pull request that folds the notes into it, until this repository has a fold job.

## What this repository is

A public forecasting bot. It forecasts questions on Metaculus bot tournaments and ForecastBench, writes every forecast to an append-only ledger before posting, and scores the record against plain baselines. It serves Krish's purpose, "I see what is coming before it is obvious and make it legible to people while it still counts", by making a record a third party scores.

It is deliberately separate from the private AI observatory, whose calls are internal only by Krish's ruling. Nothing flows from there to here.

## Rules

1. **A forecast posted in public is a publication under Krish's name and is permanent.** Nothing here publishes on a merge or on a clock. Every workflow that could post starts by hand, with `dry_run` defaulting to true. A real post needs `dry_run` false on that run AND the repository variable `ALLOW_REAL_SUBMISSION` set to `yes`. Only Krish sets that variable. No session sets it, asks a tool to set it, or adds a schedule. One workflow is the exception to the last point and to nothing else in this rule: `.github/workflows/read-daily.yml` runs once a day and only reads public sources (Ruling, Krish, 2026-12-28: "Daily reading only"). It holds no secret, variable or input, posts no forecast, makes no model call, and its command never loads the code that forecasts, spends, posts or writes the ledger (`tests/test_daily.py`). No other workflow may have a schedule, and this one may not be given anything more to do. Spending is a separate switch: any run on the model route `fleet` is a paid model call, in a dry run too, and is refused before any model call unless the repository variable `ALLOW_PAID_MODEL_CALLS` is exactly `true`. It is absent by default, only Krish sets it, and `ALLOW_REAL_SUBMISSION` never stands in for it.
2. **Accounts and names are Krish's.** The Metaculus account and bot name, the ForecastBench registration, the organisation name and the public model name are his to create and choose. Never create an account or pick a public name. A ForecastBench model name cannot be changed or removed once posted.
3. **Ledger first.** Every forecast is appended to the ledger before it is posted, in a dry run too. Lines are only added. A question that has a posted line takes no further forecast. On every pull request `forecast-bot ledger verify` must pass, and so must `forecast-bot ledger check-append` against the base branch's ledger: the chain alone does not notice lines cut off the end or a file written again. Never rewrite, reorder or shorten `ledger/forecasts.jsonl`, and never start a real run while a `ledger/run-*` branch is unmerged.
4. **No provider key.** Model calls go through `ModelClient`. The live route is Control Center's fleet model route, `POST {CONTROL_CENTER_URL}/api/models/forecasting-bot`, on this repository's own caller token (the secret `FLEET_MODEL_TOKEN`), inside its daily cap. Do not add OpenRouter, OpenAI, Anthropic or any other provider key as a path. The request and response shape in `src/forecast_bot/model_client.py` was confirmed against Control Center's `docs/app/everywhere/fleet-models.md` on 2026-12-25. The first live calls worked on 2026-12-27. The client stays shut until `FLEET_ROUTE_SHAPE_CONFIRMED` is set, and no run on the route starts without `ALLOW_PAID_MODEL_CALLS` (rule 1). When the route says a cap is reached (HTTP 429), the run stops asking; do not add a retry. A provider failure (HTTP 502) is tried once more and no further, because the route has already tried twice itself. The cost the route reports for each call is what the run's cost cap counts.
5. **Public sources only.** Research reads only the hosts in `PUBLIC_HOSTS` (`src/forecast_bot/research.py`), and a redirect to any other host is refused. Never read the private observatory, Control Center's records or any private system for a forecast, and never copy anything from them into this tree. Adding a host is a reviewed change with a recorded fixture.
6. **Guardrails are code, and each has a test that can fail.** Probabilities clipped to 0.02 to 0.98; no forecast without a source; a question cap and a cost cap per run; a ForecastBench set refused under 95% coverage of either question type. Do not loosen one to make a run pass.
7. **A change of method is a new version.** Changing the prompt, the band, the research or the aggregation bumps `METHOD_VERSION` in `src/forecast_bot/config.py`. A forecast keeps the version it was made under.
8. **Tests use recorded fixtures and no network.** `tests/conftest.py` blocks sockets and removes keys. A new outside interface is read live first, pinned, and tested from a recording.
9. **Runner logs are public.** Never print a secret, a token, a bearer or a response body that might repeat one: for a failed request, print the status code and a fixed sentence. Name a secret by its symbol only. Every action a workflow uses is pinned to a full commit SHA, with its tag in a comment.
10. **Voice.** No em dashes anywhere. British English, plain enough for a 12 year old. No hype.

## Where things are

| Path | What it holds |
|---|---|
| `NOW.md` | Where it stands today |
| `docs/NORTH_STAR.md` | The proposal for the number; only Krish sets it |
| `docs/RUNBOOK.md` | The first-run sequence, the two workflows, what to do when something is off |
| `docs/QUALITY_MANUAL.md` | What good means for each part, its check and its last reading |
| `src/forecast_bot/config.py` | Every number and name a guardrail rests on |
| `src/forecast_bot/metaculus_bot.py` | `LedgerFirstBot`, the forecasting-tools subclass |
| `src/forecast_bot/forecastbench.py` | Question set reader, forecast set builder and validator |
| `src/forecast_bot/model_client.py` | The model door: fixture client and the fleet route client |
| `src/forecast_bot/research.py` | Public research and the host allowlist |
| `src/forecast_bot/planning.py`, `src/forecast_bot/news.py` | The model's own searches, and recent news |
| `src/forecast_bot/official.py` | The European Central Bank's and the New York Fed's own figures, for the ForecastBench questions about them |
| `src/forecast_bot/entry.py`, `src/forecast_bot/daily.py` | Where the command starts, and the daily reading, kept apart from everything that can post or spend |
| `src/forecast_bot/compare.py`, `src/forecast_bot/crowd.py` | The comparison with the crowd and its bar, and the questions it uses (ForecastBench's questions at live Polymarket prices, never used as research) |
| `src/forecast_bot/ledger.py`, `ledger/` | The ledger format, its checks, and the ledger itself once a real run exists |
| `src/forecast_bot/pending.py` | The check that refuses a real run that could fork the ledger |
| `src/forecast_bot/scorer.py` | Brier score, baselines, seeded paired bootstrap, and the count of forecasts with no outcome |
| `src/forecast_bot/guardrails.py` | The guardrails |
| `tests/` | The tests and their recorded fixtures |
| `.github/workflows/` | `ci.yml` (pull requests only), the two hand-started workflows that can post, `compare.yml`, which cannot, and `read-daily.yml`, the one with a schedule, which only reads |

## Checks before pushing

`uv run ruff check .`, `uv run pytest`, `uv run forecast-bot ledger verify` and `node scripts/check-quality-manual.mjs`. CI runs the same on every pull request, and also compares the ledger with the base branch's copy.

## Krish canon

ai-harness's reconciler inserts the rendered Krish canon block below this heading once this repository is in its state/fleet.yaml. Never hand-write it.

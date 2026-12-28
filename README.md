# forecasting-bot

A public forecasting bot. Every forecast it makes is dated, written to an append-only ledger before it is posted, and scored by a third party (Metaculus, ForecastBench), so the record cannot be argued with.

**Outcome it exists to get:** a public, third-party-scored record that shows whether the bot sees what is coming before it is obvious. The number that would measure it is a proposal waiting on Krish: [docs/NORTH_STAR.md](docs/NORTH_STAR.md). Where it stands today: [NOW.md](NOW.md).

**Nothing has been posted.** Every workflow that could post starts by hand and is a dry run unless Krish does two separate things on purpose. One workflow runs on a schedule: once a day it reads the public sources and says how many answered. It cannot forecast, spend or post.

## How it works

1. **Research.** For each question the bot reads public pages only (`src/forecast_bot/research.py`). The model first names up to three things to look up; the bot reads those Wikipedia articles and the last 14 days of its news pages (`src/forecast_bot/planning.py`, `src/forecast_bot/news.py`). A ForecastBench question about a figure the European Central Bank or the New York Fed publishes is also given that figure, from the bank itself (`src/forecast_bot/official.py`). No source, no forecast. Whether that is good enough is measured, not claimed: `forecast-bot compare`.
2. **Model.** One prompt goes through one door, `ModelClient` (`src/forecast_bot/model_client.py`). The bot holds no provider key.
3. **Guardrails.** The probability is clipped to 0.02 to 0.98, and a run stops at its question cap and its cost cap (`src/forecast_bot/guardrails.py`).
4. **Ledger first.** The forecast is appended to the ledger (`ledger/README.md`) before anything is posted. A posted forecast is never rewritten. The ledger's chain is checked within the file, and every pull request is checked against the base branch's copy, which must be the exact start of the new one.
5. **Score.** `forecast-bot score` gives the Brier score against always saying 0.5 and against the platform's own number (on Metaculus the community prediction when the forecast was made; on ForecastBench the market's value about 10 days earlier, which the model is also shown), with a seeded interval, and says "too few resolved questions" under 30. It says how many forecasts had no outcome, and gives no skill figure at all when more than 10% of the forecasts that are due lack one.

## Run it

It needs [uv](https://docs.astral.sh/uv/). Nothing below touches the network or needs a key.

```
uv sync --locked
uv run pytest
uv run forecast-bot metaculus --questions-file tests/fixtures/metaculus/questions.json --research fixture
uv run forecast-bot forecastbench build --question-set tests/fixtures/forecastbench/2026-12-20-llm.excerpt.json --research fixture --max-questions 600
uv run forecast-bot ledger verify
uv run forecast-bot score
```

## The switches

A real post, or a forecast set under Krish's organisation's name, needs both:

- the `dry_run` box unticked on that one run of the workflow, and
- the repository variable `ALLOW_REAL_SUBMISSION` set to `yes`, which only Krish sets. It is absent by default.

Either one missing means a dry run. A fixture model's forecasts are refused even with both. A real run is also refused outside the workflow, from any branch but the default one, and while an earlier real run's ledger lines are waiting to merge. `tests/test_guardrails.py`, `tests/test_cli.py` and `tests/test_repository_walls.py` hold this.

Spending has its own switch. A run on the model route `fleet` is a paid model call, in a dry run too, so it is refused before any model call unless the repository variable `ALLOW_PAID_MODEL_CALLS` is exactly `true`. It is absent by default.

## What is built on

- [Metaculus/forecasting-tools](https://github.com/Metaculus/forecasting-tools) 0.3.8: `LedgerFirstBot` subclasses its `ForecastBot` and posts through its `MetaculusClient`.
- [Metaculus/metac-bot-template](https://github.com/Metaculus/metac-bot-template): the shape of the bot and the smoke test on the bot-testing tournament.
- [ForecastBench](https://github.com/forecastingresearch/forecastbench) and its wiki: the question set and forecast set formats and the rules.

Operations and the first-run sequence: [docs/RUNBOOK.md](docs/RUNBOOK.md). Rules for anyone working here: [AGENTS.md](AGENTS.md). What good means for each part: [docs/QUALITY_MANUAL.md](docs/QUALITY_MANUAL.md).

## Licence

None yet. Until Krish chooses one, all rights are reserved. Test fixtures from ForecastBench and Wikipedia keep their own licence (`tests/fixtures/README.md`).

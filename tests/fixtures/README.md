# Test fixtures

Tests read these files and nothing else. No test opens a network connection (`tests/conftest.py` blocks sockets).

| File | What it is | Where it came from |
|---|---|---|
| `forecastbench/2026-12-20-llm.excerpt.json` | 40 real questions (20 market, 20 dataset) from the ForecastBench question set due 2026-12-20, unchanged apart from being fewer | [forecastbench-datasets](https://github.com/forecastingresearch/forecastbench-datasets), `datasets/question_sets/2026-12-20-llm.json`, copied 2026-12-25. Copyright Forecasting Research Institute, licensed CC BY-SA 4.0 |
| `wikipedia/current-events-2026-12-25-26.json` | Two real daily news pages from the MediaWiki Action API (`prop=revisions`), recorded 2026-12-27 | en.wikipedia.org. Text from Wikipedia, CC BY-SA 4.0 |
| `wikipedia/search-nepa.json` | One real answer from the MediaWiki Action API (`generator=search` with `prop=extracts|info`), recorded 2026-12-25 | en.wikipedia.org. Article text is by Wikipedia contributors, licensed CC BY-SA 4.0 |
| `ecb/yield-curve.csv` | Four real euro-area yield curve series, three days each, from the European Central Bank's data service (`YC` dataset), recorded 2026-12-28 | data-api.ecb.europa.eu. Source: European Central Bank, whose figures may be used free of charge when it is named and they are not altered |
| `nyfed/effr.json`, `nyfed/sofrai.json` | Three days of the effective federal funds rate and of the averages of the secured overnight financing rate, recorded 2026-12-28 | markets.newyorkfed.org. Source: Federal Reserve Bank of New York, which does not endorse this use |
| `metaculus/questions.json` | Three made-up binary questions in the shape of forecasting-tools' `BinaryQuestion` | Written by hand. It is not a recording: reading Metaculus needs a token this repository does not have yet |
| `fleet/answer-from-document.json` | The shape of an answer from the fleet model route, with made-up values | Written by hand from the route's document, confirmed 2026-12-25: `{ok, model, text, usage: {input_tokens, output_tokens}, cost_usd}`. It is not a recording: this repository is not a caller yet and has never called the route |

The first Metaculus dry run with a real token is the first test of the real question shape. `docs/RUNBOOK.md` says what to read in its log.

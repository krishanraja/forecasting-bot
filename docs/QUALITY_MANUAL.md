# Quality manual

**What this repository makes.** Dated public forecasts on questions a third party resolves, a ledger that proves what was said and when, and a score against plain baselines.

**What 11 out of 10 means.** A stranger can take the ledger, the platform's own record and the outcomes, and reach the same score without trusting anyone here. And that score beats always saying 0.5 with the whole interval clear of zero. Beating the crowd is the bar after that. Both are proposals until Krish sets the North Star ([NORTH_STAR.md](NORTH_STAR.md)).

**Where it stands, 25 December 2026.** Built and tested offline; never run for real. The research step is the weakest part: live, it found a source for 85% of a sample of real questions, under the 95% a ForecastBench round needs. No account, no token, no model call and no posted forecast exists. The tests hold the walls and the sums. Nothing yet says whether the forecasts are any good.

## How to use this

1. Pick one part below. Read its entry, then the file it names.
2. Follow [The loop](#the-loop). Change one thing.
3. Prove it with the named check, then with the named judge on the next real run.
4. Write the reading into **Last result** with its date. If something got through, add a row to the misses table.

`uv run pytest` runs every file in `tests/` on every pull request.

## The parts

### The two switches

- **Bar.** Nothing is posted, and no set is built under Krish's name, unless `dry_run` is false on that run and the variable `ALLOW_REAL_SUBMISSION` is `yes`. No schedule, no post on a merge ([AGENTS.md](../AGENTS.md), rule 1).
- **Good.** `tests/test_cli.py`: with `--dry-run false` and no variable the command exits 2 and writes no file.
- **Bad.** None seen. The risk is a later change that adds a `schedule:` or a default of false.
- **Check.** Blocks the merge: `uv run pytest` runs `tests/test_repository_walls.py` (each workflow starts by hand only, `dry_run` defaults to true, the job holding secrets cannot write, inputs never reach a shell by pasting), `tests/test_guardrails.py` and `tests/test_cli.py`. They read the workflow files; they cannot see the repository's variables or who may set them.
- **Judge.** Krish, reading `Mode:` on the first line of each run's log.
- **Last result.** 25 December: an independent reviewer planted 44 faults, one at a time; 39 failed a test, among them a schedule, a default of false and a hard-coded variable. Which 5 survived did not reach the repair session, so they are not yet tests. No workflow has run on GitHub.
- **Raise it.** Get the list of the 5 planted faults that survived and write a failing test for each. After the first dry run on GitHub, confirm the bot account shows no forecast, and write that here.
- **Stop when.** Never. This is the wall.

### The ledger

- **Bar.** Every forecast is a line before it is posted. Lines are only added: the earlier copy is always the exact start of the new one. A posted question takes no further forecast, and a forecast that is live always has its posted line ([ledger/README.md](../ledger/README.md)).
- **Good.** `tests/test_metaculus_bot.py`, "a real run writes the ledger before it posts": the stand-in for Metaculus reads the ledger at the moment of the post and finds the forecast line there.
- **Bad.** 25 December, found in review before any real run: with the last two lines cut off, or one probability changed and the chain rebuilt, the chain check still passed, and the documents said it would not. Known gaps that remain: if a run posts and its `record` job then fails, the lines live only in the run's artifact for 90 days; and nothing here can stop someone with push rights from replacing the file on the default branch.
- **Check.** Blocks the merge: `uv run pytest` runs `tests/test_ledger.py` (a changed or reordered line fails the chain; a cut-off tail and a rebuilt file pass the chain and fail the comparison with the earlier copy; a posted key cannot be written again) and `tests/test_pending.py` (a real run is refused while an earlier run's lines are unmerged), and `uv run forecast-bot ledger verify` checks the committed ledger's chain. The CI step `The ledger only grows` compares the ledger with the base branch's copy. None of these can tell whether the platform's record matches the ledger, and CI does not start by itself on the pull request a workflow opens, so the `record` job runs the comparison itself before it pushes.
- **Judge.** Anyone comparing a ledger line with the forecast shown on the platform.
- **Last result.** 25 December: 0 lines; the chain check passes on an empty ledger.
- **Raise it.** After the first real run, compare three ledger lines with the bot account by hand. Then build the comparison as a command.
- **Stop when.** A command compares every posted line with the platform and has agreed on 100 lines.

### Calibration guardrails

- **Bar.** Probabilities inside 0.02 to 0.98. No forecast without a research source. A question cap and a cost cap on every run, with an unreported cost counted at the assumed price.
- **Good.** `tests/test_metaculus_bot.py`: a reply of "100%" is recorded and posted as 0.98; with no source the model is never called.
- **Bad.** None seen. The band is a judgement, not a measurement.
- **Check.** Blocks the merge: `uv run pytest` runs `tests/test_guardrails.py`, `tests/test_metaculus_bot.py` and `tests/test_forecastbench.py`. They prove the caps hold; they do not say the band is the right width.
- **Judge.** Resolved forecasts: how often the forecasts near 0.02 and 0.98 were wrong.
- **Last result.** Never measured: nothing has resolved.
- **Raise it.** Once 100 questions have resolved, tabulate outcomes by forecast band and move the band only under a new method version.
- **Stop when.** Two readings of 100 questions agree on the band.

### The Metaculus bot

- **Bar.** A forecasting-tools `ForecastBot` that forecasts binary questions, skips the rest, and posts only after the ledger write (`src/forecast_bot/metaculus_bot.py`).
- **Good.** `tests/test_metaculus_bot.py`: the median of three replies is what is recorded and posted.
- **Bad.** The questions in the tests are written by hand, because reading Metaculus needs a token. The first dry run with a token is the first meeting with a real question.
- **Check.** Blocks the merge: `uv run pytest` runs `tests/test_metaculus_bot.py` against a stand-in for `MetaculusClient`. It cannot catch a change in what Metaculus returns.
- **Judge.** The bot account on Metaculus, and the run log.
- **Last result.** Never run against Metaculus.
- **Raise it.** Do runbook step 4. Record one real question as a fixture, with nothing private in it.
- **Stop when.** A recorded real question is in the tests and three real runs have posted what the ledger says.

### ForecastBench sets

- **Bar.** A forecast set in the wiki's format, answering the question set it names, refused under 95% coverage of market or dataset questions, at most 3 a round and 1 under the organisation's name (`src/forecast_bot/forecastbench.py`).
- **Good.** `tests/test_forecastbench.py` reads 40 real questions from the set due 2026-12-20 and builds a set the validator accepts; 19 of 20 builds and 18 of 20 is refused.
- **Bad.** The wiki says a set has 500 questions; the real one had 485. The reader never assumes the count.
- **Check.** Blocks the merge: `uv run pytest` runs `tests/test_forecastbench.py` and `tests/test_cli.py`. The validator is this repository's reading of the wiki; ForecastBench's own checker has not seen a file from here.
- **Judge.** ForecastBench, when it accepts or rejects an uploaded file.
- **Last result.** 25 December: the full real set of 485 questions was read and a 1,484-forecast dry-run set built and validated by hand in the build session, with the fixture model. Nothing uploaded.
- **Raise it.** Submit one round under the anonymous number and read what ForecastBench does with it.
- **Stop when.** Two rounds accepted with no correction.

### The model door

- **Bar.** No provider key in the tree. One interface, a fixture client for tests and the fleet route client, which refuses to call until its shape is confirmed (`src/forecast_bot/model_client.py`).
- **Good.** `tests/test_model_client.py`: a 200 with an error page is an error, and the bearer never appears in a message.
- **Bad.** 25 December, found in review: the first guess sent the prompt as `prompt`; the route's document says `user`. Corrected from the document. Still never called, so still marked UNVERIFIED AGAINST THE LIVE ROUTE.
- **Check.** Blocks the merge: `uv run pytest` runs `tests/test_model_client.py` and `tests/test_repository_walls.py` (no provider key named in code or workflows). They test the client against this repository's reading of the route's document, not against Control Center.
- **Judge.** Control Center's fleet model document, then a real call.
- **Last result.** Never called.
- **Raise it.** Runbook step 5: read the document again on the day, make one dry-run call, and record its real answer as a fixture in place of the hand-written one.
- **Stop when.** A recorded real response is in the tests.

### Public research

- **Bar.** Only the hosts in `PUBLIC_HOSTS`, over https. A failed read is an error, never zero sources passed off as research (`src/forecast_bot/research.py`).
- **Good.** `tests/test_research.py` reads a recorded Wikipedia answer into three sources in rank order.
- **Bad.** 25 December, while recording that fixture: Wikipedia answered 200 with an HTML error page for one user agent. The code now treats a body that is not JSON as a failed read.
- **Check.** Blocks the merge: `uv run pytest` runs `tests/test_research.py` (private and look-alike hosts are refused). It does not judge whether a source helps the forecast.
- **Judge.** A person reading the reports of a dry run.
- **Last result.** 25 December, live, 20 real ForecastBench questions: a source for 17 (85%), none for 2 (both share-price questions), and 1 lost to HTTP 429 after four tries. The 20 took about 8 minutes because Wikipedia throttled the reads. Under the 95% a round needs.
- **Raise it.** Add one more public source, read live first, with a recorded fixture and its host in `PUBLIC_HOSTS`. Then run a full ForecastBench dry run with live research on GitHub and read the two coverage lines.
- **Stop when.** Fewer than 5% of questions in a round end with no source.

### The scorer

- **Bar.** Brier against always-0.5 and against the platform's number (Metaculus: the community prediction when the forecast was made; ForecastBench market questions: the value at freeze, about 10 days before the due date, named as such), ForecastBench market and dataset questions scored apart, a seeded paired bootstrap that resamples whole questions, and "too few resolved questions" under 30 (`src/forecast_bot/scorer.py`).
- **Good.** `tests/test_scorer.py`: a hand-computed Brier, an interval pinned to known numbers, and 50 forecasts on 10 questions still counted as 10.
- **Bad.** 25 December, found in review: the ForecastBench freeze value was labelled as the community prediction at forecast time. It is about 10 days old and the model is shown it, so repeating it beats always-0.5 on market questions. The scorer now names it and says so. Outcomes are typed in by hand today.
- **Check.** Blocks the merge: `uv run pytest` runs `tests/test_scorer.py`. It proves the sums, not the outcomes fed to them.
- **Judge.** The platforms' own leaderboards.
- **Last result.** 25 December: "too few resolved questions: 0 resolved, 30 needed".
- **Raise it.** Read outcomes from ForecastBench's published resolution sets instead of by hand.
- **Stop when.** The scorer's Brier matches the platform's on the same questions to two decimal places.

### Forecast quality

- **Bar.** Proposed: better than always saying 0.5, with the whole 90% interval below zero ([NORTH_STAR.md](NORTH_STAR.md)).
- **Good.** None yet.
- **Bad.** None yet.
- **Check.** None yet: there is nothing to check until forecasts resolve. It should be the scorer's verdict line, read after each round.
- **Judge.** Outcomes.
- **Last result.** Never measured.
- **Raise it.** Get the first real forecasts posted.
- **Stop when.** Krish sets the bar and it is met.

## The loop

1. Read the part's entry and its **Bad**.
2. Write the test that fails for the fault, and see it fail.
3. Make the smallest change. If it changes what the bot would say, bump `METHOD_VERSION`.
4. Run the checks in [AGENTS.md](../AGENTS.md).
5. Write the new reading here, with the date.

## Misses that became checks

| Date | What got through | What stops it now |
|---|---|---|
| 25 December | A 200 answer holding an HTML error page would have read as "no sources" | `tests/test_research.py`, "an html error page is a failed read" |
| 25 December | Wikipedia answered HTTP 429 to back-to-back reads, which crashed the first live run | `tests/test_research.py`: a busy answer is retried slowly, then is a failed read; requests are spaced |
| 25 December | The ForecastBench wiki's count of 500 questions was wrong for the real set | `tests/test_forecastbench.py` reads the real shape and never asserts a count of 500 |
| 25 December | A ledger with its last lines cut off, or rebuilt with a fresh chain, passed `ledger verify` | `tests/test_ledger.py`: both pass the chain and fail `check_extends`; the CI step `The ledger only grows` |
| 25 December | Two real runs could both extend the same last ledger line | `tests/test_pending.py`: a real run is refused while a `ledger/run-*` branch is unmerged; one shared queue for both workflows |
| 25 December | A forecast whose comment failed would be live with no posted line, and never scored | `tests/test_metaculus_bot.py`: the posted line is written after the prediction and before the comment |
| 25 December | The fleet route request used `prompt`; the route reads `user` | `tests/test_model_client.py`: the request is the shape the route's document gives |
| 25 December | A capped model route would have been asked again for every remaining question | `tests/test_forecastbench.py` and `tests/test_metaculus_bot.py`: one cap answer ends the run's model calls |
| 25 December | Six research requests started at once, so the one-second spacing did not hold | `tests/test_research.py`: requests from many threads go one at a time |
| 25 December | The runbook's ForecastBench dry run would have read Wikipedia for hours and then refused | `tests/test_repository_walls.py`: the workflow's research input defaults to `fixture` |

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

- **Bar.** Nothing is posted, and no set is built under Krish's name, unless `dry_run` is false on that run and the variable `ALLOW_REAL_SUBMISSION` is `yes`. Nothing is spent on a model unless the variable `ALLOW_PAID_MODEL_CALLS` is exactly `true`, in a dry run too. No schedule but the daily reading, which can do neither, and no post on a merge ([AGENTS.md](../AGENTS.md), rule 1).
- **Good.** `tests/test_cli.py`: with `--dry-run false` and no variable the command exits 2 and writes no file; a dry run on the fleet route without the spending variable exits 2, names the variable and makes no call.
- **Bad.** 25 December, found in review before any run: a dry run with model route `fleet` would have made a paid call with neither switch set. Five walls also had no test: the refusal to submit from fixture research, the refusal to submit from a questions file, the model name given twice, the ledger's canonical form, and secret printing beyond `echo`. Each now has one.
- **Check.** Blocks the merge: `uv run pytest` runs `tests/test_repository_walls.py` (each workflow that could post starts by hand only, only `read-daily.yml` has a schedule and it holds no secret, variable or input, `dry_run` defaults to true, the job holding secrets cannot write, inputs never reach a shell by pasting, the spending variable comes only from the repository's variables, every action is pinned to a full commit SHA, and no step prints a secret by `echo`, `printenv`, an environment dump, a secrets context turned to text, or a shell trace), `tests/test_guardrails.py` and `tests/test_cli.py`. They read the workflow files; they cannot see the repository's variables or who may set them, and the secret-printing check knows the ways listed in it, not every way.
- **Judge.** Krish, reading `Mode:` on the first line of each run's log.
- **Last result.** 25 December: an independent reviewer planted 44 faults, one at a time; 39 failed a test, among them a schedule, a default of false and a hard-coded variable. The 5 that survived reached a second repair pass the same day and each now fails a test, as does each of the other fixes of that pass: 49 faults were planted one at a time in a scratch copy and every one turned a test red. No workflow that could post has run on GitHub.
- **Raise it.** After the first dry run on GitHub, confirm the bot account shows no forecast, and write that here.
- **Stop when.** Never. This is the wall.

### The ledger

- **Bar.** Every forecast is a line before it is posted. Lines are only added: the earlier copy is always the exact start of the new one. A posted question takes no further forecast, and a forecast that is live always has its posted line ([ledger/README.md](../ledger/README.md)).
- **Good.** `tests/test_metaculus_bot.py`, "a real run writes the ledger before it posts": the stand-in for Metaculus reads the ledger at the moment of the post and finds the forecast line there.
- **Bad.** 25 December, found in review before any real run: with the last two lines cut off, or one probability changed and the chain rebuilt, the chain check still passed, and the documents said it would not. Also 25 December: `forecastbench mark-posted` wrote each posted line as it checked it, so a mismatch on a later forecast left the earlier ones marked. It now checks every forecast first and writes all the lines in one go, or none. Known gaps that remain: if a run posts and its `record` job then fails, the lines live only in the run's artifact for 90 days; and nothing here can stop someone with push rights from replacing the file on the default branch.
- **Check.** Blocks the merge: `uv run pytest` runs `tests/test_ledger.py` (a changed or reordered line fails the chain; a last line rewritten out of canonical form fails; a cut-off tail and a rebuilt file pass the chain and fail the comparison with the earlier copy; a posted key cannot be written again; several forecasts are marked posted together or not at all) and `tests/test_pending.py` (a real run is refused while an earlier run's lines are unmerged), and `uv run forecast-bot ledger verify` checks the committed ledger's chain. The CI step `The ledger only grows` compares the ledger with the base branch's copy. None of these can tell whether the platform's record matches the ledger, and CI does not start by itself on the pull request a workflow opens, so the `record` job runs the comparison itself before it pushes.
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
- **Bad.** The questions in the tests are written by hand, because reading Metaculus needs a token. The first dry run with a token is the first meeting with a real question. 25 December, found in review: a refused request would have put the whole of Metaculus's answer in the public log, through the error text and through forecasting-tools' own log line. Both now give the status code and a fixed sentence. The prompt also left out the close date; method-v2 adds the close date and the resolution date where the question carries them.
- **Check.** Blocks the merge: `uv run pytest` runs `tests/test_metaculus_bot.py` against a stand-in for `MetaculusClient` (the prompt is pinned by hash, so a change of wording without a new method version fails; a refused post or read names the status code and never the body). It cannot catch a change in what Metaculus returns.
- **Judge.** The bot account on Metaculus, and the run log.
- **Last result.** Never run against Metaculus.
- **Raise it.** Do runbook step 4. Record one real question as a fixture, with nothing private in it.
- **Stop when.** A recorded real question is in the tests and three real runs have posted what the ledger says.

### ForecastBench sets

- **Bar.** A forecast set in the wiki's format, answering the question set it names, refused under 95% coverage of market or dataset questions, at most 3 a round and 1 under the organisation's name (`src/forecast_bot/forecastbench.py`).
- **Good.** `tests/test_forecastbench.py` reads 40 real questions from the set due 2026-12-20 and builds a set the validator accepts; 19 of 20 builds and 18 of 20 is refused.
- **Bad.** The wiki says a set has 500 questions; the real one had 485. The reader never assumes the count. 25 December, found in review: `forecastbench validate` said "Valid" for a set under coverage. It now holds a file to the same 95% the build does and exits 2 under it.
- **Check.** Blocks the merge: `uv run pytest` runs `tests/test_forecastbench.py` and `tests/test_cli.py`. The validator is this repository's reading of the wiki; ForecastBench's own checker has not seen a file from here.
- **Judge.** ForecastBench, when it accepts or rejects an uploaded file.
- **Last result.** 25 December: the full real set of 485 questions was read and a 1,484-forecast dry-run set built and validated by hand in the build session, with the fixture model. Nothing uploaded.
- **Raise it.** Submit one round under the anonymous number and read what ForecastBench does with it.
- **Stop when.** Two rounds accepted with no correction.

### The model door

- **Bar.** No provider key in the tree. One interface, a fixture client for tests and the fleet route client, which refuses to exist until its shape is confirmed and paid calls are allowed (`src/forecast_bot/model_client.py`). The caller is `forecasting-bot` and the secret is `FLEET_MODEL_TOKEN`. A cap answer ends the run's model calls; a provider failure is tried once more; the cost the route reports is what the cost cap counts.
- **Good.** `tests/test_model_client.py`: a 200 with an error page is an error, a 429 is never asked again, a 502 is asked exactly once more, and the token never appears in a message.
- **Bad.** 25 December, found in review: the first guess sent the prompt as `prompt`; the route's document says `user`. Corrected from the document. A second pass the same day confirmed the whole contract against the document: the address, the header, the request, the answer and each error. The secret and the caller went by names of this repository's own invention and now go by the registered ones. Never called, so the first live call is still unproven.
- **Check.** Blocks the merge: `uv run pytest` runs `tests/test_model_client.py` and `tests/test_repository_walls.py` (no provider key named in code or workflows; the old names appear nowhere). They test the client against this repository's reading of the route's document, not against Control Center, and an error's body is never printed: only a code from the document's own list.
- **Judge.** Control Center's fleet model document, then a real call.
- **Last result.** 27 December: first live run (52108689682, dry run). The route answered both calls, for 0.0032 US dollars. One reply had no answer line the bot could read; the reader now accepts bold marks and keeps an unread reply (`tests/test_forecaster.py`).
- **Raise it.** Runbook step 5: read the document again on the day, make one dry-run call, and record its real answer as a fixture in place of the hand-written one.
- **Stop when.** A recorded real response is in the tests.

### Public research

- **Bar.** Only the hosts in `PUBLIC_HOSTS`, over https, on every hop: a redirect to any other host is refused. A failed read is an error, never zero sources passed off as research (`src/forecast_bot/research.py`). The model names the searches (`src/forecast_bot/planning.py`), and recent news is added when it shares two rare words with the question (`src/forecast_bot/news.py`). A ForecastBench question about a figure the European Central Bank or the New York Fed publishes is given that exact figure (`src/forecast_bot/official.py`), and a near match is never used in its place.
- **Good.** `tests/test_research.py` reads a recorded Wikipedia answer into three sources in rank order.
- **Bad.** 25 December, while recording that fixture: Wikipedia answered 200 with an HTML error page for one user agent. The code now treats a body that is not JSON as a failed read. 28 December: Wikipedia answered 200 with an error of its own inside (`cirrussearch-too-busy-error`), which read as "no sources" until that day.
- **Check.** Blocks the merge: `uv run pytest` runs `tests/test_better_research.py`, `tests/test_official.py` and `tests/test_research.py` (private and look-alike hosts are refused, as a first address and as the target of a redirect; an empty, unreadable or error answer is never "nothing found"). It does not judge whether a source helps the forecast.
- **Judge.** A person reading the reports of a dry run.
- **Last result.** 25 December, live, 20 real ForecastBench questions: a source for 17 (85%), none for 2 (both share-price questions), and 1 lost to HTTP 429 after four tries. The 20 took about 8 minutes because Wikipedia throttled the reads. Under the 95% a round needs. 27 December, live, with searches typed by hand: a question on the president's wealth found "Wealth of Donald Trump", where plain research had found the New York Mets. Not yet measured with the model's own searches. 28 December, live: the two central banks' figures answer 31 of the 485 questions in the set of 20 December (26 and 5).
- **Raise it.** Run `compare.yml` on the fleet route and read the verdict. Then run a full ForecastBench dry run with live research on GitHub and read the two coverage lines.
- **Stop when.** Fewer than 5% of questions in a round end with no source.

### The daily reading

- **Bar.** Once a day, read what a forecast would read and say truthfully how much of it answered. Red when under 90% of the expected sources were read, when any one source gave nothing, or when no questions were read. It can never forecast, spend, post or write the ledger (`src/forecast_bot/daily.py`).
- **Good.** `tests/test_daily.py` starts the command in a fresh process and finds none of the code that posts, spends or records among what was loaded.
- **Bad.** 28 December, found by running it live: asking the European Central Bank for 26 series one at a time timed out, and three refusals in a row then hid that the rest had never been asked. Neighbouring series now share a request.
- **Check.** Blocks the merge: `uv run pytest` runs `tests/test_daily.py` (each way a source can fail has its own word, one host down fails the day, old answers do not count) and `tests/test_repository_walls.py` (the workflow's schedule, permissions and command). They use recorded answers. They cannot tell whether GitHub ran the schedule.
- **Judge.** The table on the run's page.
- **Last result.** 28 December, run live from a cloud session, not yet from GitHub: red, as it should have been. 38 of 47 expected sources were read (81%). The question set, the live prices, the news pages and all 31 central bank figures answered. Wikipedia refused 9 of its 10 searches with HTTP 429, even with ten seconds between them; earlier the same day it had refused 2 of 20.
- **Raise it.** Read the first seven runs on GitHub and write here which sources refuse its addresses.
- **Stop when.** Thirty runs in a row have finished and every red one named a real fault.

### The comparison with the crowd

- **Bar.** The same questions, forecast with plain and with planned research, against today's Polymarket price on questions ForecastBench has vetted, chosen by a seeded rule in code (`src/forecast_bot/crowd.py`, `src/forecast_bot/compare.py`). To pass: 20 questions or more, an average gap of 8 points or less, no more than 10% of questions over 25 points away, and no worse than plain research. The bar was written before the first run. Do not move it after one.
- **Good.** The report lists the worst answers first, so the bad ones are read.
- **Bad.** Reading a pass as foresight. Near the crowd means not wildly wrong, and no more.
- **Check.** Blocks the merge: `uv run pytest` runs `tests/test_better_research.py` (the bar, a missed question, and that the command cannot post) and `tests/test_repository_walls.py` (the workflow has no posting switch and cannot write).
- **Judge.** A person reading the ten worst answers.
- **Last result.** 27 December: the first run (52113312313) found no questions and spent nothing, because Metaculus shows a bot account no crowd number outside its testing area. The questions now come from ForecastBench's set of 20 December with live Polymarket prices; a list from Manifold was read and rejected for poor questions. No answer of the bot's had been seen when the source changed, and the bar did not move. The second run (52113864410, 0.0639 US dollars) was NOT PASSED: over 22 questions the average gap was 29.9% with planned research and 29.7% with plain, against 19.4% for always saying 50%, and 14 of the 22 were more than 25% away.
- **Raise it.** A stronger model with live web search, at a price Krish agrees first. Better Wikipedia searches did not help. Run this again after any change of method and keep each report.
- **Stop when.** Real outcomes give the scorer 30 resolved questions; then the scorer is the judge.

### The scorer

- **Bar.** Brier against always-0.5 and against the platform's number (Metaculus: the community prediction when the forecast was made; ForecastBench market questions: the value at freeze, about 10 days before the due date, named as such), ForecastBench market and dataset questions scored apart, a seeded paired bootstrap that resamples whole questions, "too few resolved questions" under 30, a stated count of forecasts with no outcome, and no skill figure at all when more than 10% of the due forecasts lack one (`src/forecast_bot/scorer.py`).
- **Good.** `tests/test_scorer.py`: a hand-computed Brier, an interval pinned to known numbers, and 50 forecasts on 10 questions still counted as 10.
- **Bad.** 25 December, found in review: the ForecastBench freeze value was labelled as the community prediction at forecast time. It is about 10 days old and the model is shown it, so repeating it beats always-0.5 on market questions. The scorer now names it and says so. Also found in review: a forecast with no outcome was dropped without a word, so a score over only the outcomes someone chose to type in would have looked like the whole record. The report now counts them and withholds every figure past 10% of due forecasts. Outcomes are typed in by hand today. Two limits remain. A forecast that carries no date (a question that gave none) cannot be told to be due, so it is counted apart and does not trip the 10%. And the interval treats questions as independent, so it is too narrow when questions hang on the same event; the report says so and does not correct for it.
- **Check.** Blocks the merge: `uv run pytest` runs `tests/test_scorer.py`. It proves the sums and the count of missing outcomes, not the outcomes fed to them.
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
| 25 December | A dry run on the fleet route would have made a paid model call with no switch set | `tests/test_cli.py` and `tests/test_model_client.py`: refused before any call unless `ALLOW_PAID_MODEL_CALLS` is exactly `true` |
| 25 December | Five walls had no test: submitting from fixture research, submitting from a questions file, the model name twice, the ledger's canonical form, secret printing beyond `echo` | `tests/test_cli.py`, `tests/test_ledger.py` and `tests/test_repository_walls.py`, one test each |
| 25 December | `forecastbench validate` said "Valid" for a set under coverage | `tests/test_cli.py`: 18 of 20 market questions exits 2 and never prints "Valid" |
| 25 December | `forecastbench mark-posted` marked the forecasts before a mismatch and stopped | `tests/test_cli.py` and `tests/test_ledger.py`: all or none, the ledger's bytes unchanged on a refusal |
| 25 December | The scorer dropped forecasts with no outcome without saying so | `tests/test_scorer.py`: the report counts them, and gives no figure past 10% of due forecasts |
| 25 December | A refused Metaculus request would have printed its whole answer in the public log | `tests/test_metaculus_bot.py`: the status code and a fixed sentence, in the error and in forecasting-tools' own log line |
| 25 December | Research would have followed a redirect off the allowed host | `tests/test_research.py`: refused, and the second request is never made |
| 25 December | Actions were pinned by tag, which can be moved | `tests/test_repository_walls.py`: every `uses:` is a full commit SHA with its tag in a comment |
| 25 December | The fleet secret and caller went by names Control Center never registered | `tests/test_repository_walls.py` and `tests/test_model_client.py`: `FLEET_MODEL_TOKEN` and `forecasting-bot`, and the old names appear nowhere |
| 28 December | An error inside a 200 answer from Wikipedia read as "this question has no sources" | `tests/test_research.py`: the error is named, and an answer of an unknown shape is an error too |
| 28 December | An unreadable price list read as "no market has a price" | `tests/test_better_research.py`: an empty, unreadable or misshapen list is an error |
| 28 December | A host that asked for a long wait was asked again after 30 seconds | `tests/test_research.py`: the wait is kept, or the host is not asked again |

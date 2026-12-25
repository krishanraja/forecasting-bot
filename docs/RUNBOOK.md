# Runbook

Status: Current
Owner: Krish Raja
Last verified: 2026-12-25 against the code on this branch. No step below that needs an account, a token or a model has been run yet.

A forecast posted in public is permanent and carries Krish's name. So this runbook goes slowly: every step is a dry run until the one that is marked as the first real run.

## What exists

| Thing | What it does | Can it post? |
|---|---|---|
| `Metaculus run` workflow | Reads a tournament's open questions, researches and forecasts the binary ones, writes the ledger | Only with both switches. Then it posts a prediction and a comment for each question |
| `ForecastBench build` workflow | Downloads a question set, forecasts it, builds and checks the forecast set file | Never. It makes a file. Uploading is a person's step |
| `CI` workflow | Lint, tests, ledger chain, quality manual, on pull requests | No |

There is no schedule. See "What no schedule costs" below.

## The two switches

1. `dry_run`, a tick box on each run, ticked by default.
2. The repository variable `ALLOW_REAL_SUBMISSION`, absent by default. Only Krish sets it, to `yes`.

A real run needs the box unticked and the variable set. With the box unticked and no variable, the run stops with `REFUSED` and does nothing.

## Names of secrets and variables

Set in GitHub under Settings, Secrets and variables, Actions. Values are never written anywhere in this repository.

| Name | Kind | What it is | Who provides it |
|---|---|---|---|
| `METACULUS_TOKEN` | secret | The Metaculus bot account's API token | Krish, from his bot account |
| `FORECAST_BOT_FLEET_BEARER` | secret | This repository's caller bearer for Control Center's fleet model route | Control Center, once it registers this caller with Krish's yes |
| `CONTROL_CENTER_URL` | variable | Control Center's base address, https | Krish or a session |
| `FORECAST_BOT_FLEET_CALLER` | variable | The caller name Control Center registered | From the registration |
| `FORECAST_BOT_FLEET_MODEL` | variable | The cheap model's name on that route | From Control Center's fleet model document |
| `FLEET_ROUTE_SHAPE_CONFIRMED` | variable | The date someone checked this client against that document | Whoever checked, see step 5 |
| `ALLOW_REAL_SUBMISSION` | variable | `yes` allows a real run | Krish only |

## First-run sequence for Krish

### 1. Decide the open questions

The list is at the end of this file. Steps 2 to 4 need only the first one.

### 2. Create the Metaculus bot account and its token

At https://www.metaculus.com/futureeval/participate/ . The bot's public name is yours to choose. Metaculus also asks every participant to fill in the first part of its participation form each season (three questions; the link is in the metac-bot-template README).

### 3. Add the token

Settings, Secrets and variables, Actions, New repository secret. Name `METACULUS_TOKEN`.

### 4. Smoke test on the bot-testing tournament, dry run, fixture model

Actions, Metaculus run, Run workflow. Leave every field as it is: `dry_run` ticked, tournament `bot-testing-area`, model route `fixture`, 5 questions.

Read in the log:

- `Mode: dry run, nothing is posted.`
- `Questions read N` with N above zero. This is the first time the code meets a real Metaculus question; the tests use hand-made ones.
- A `DRY RUN https://www.metaculus.com/...: 0.50` line for each binary question, and `SKIPPED ...: not a binary question` for the others.
- The last line: forecast above zero, failed zero.

Download the artifact. `out/dry-run/ledger.jsonl` has one line per forecast, each with at least one Wikipedia source. `out/dry-run/reports/` has the comment that would have been posted for each question.

Nothing is on Metaculus after this step. Check the bot account to be sure.

### 5. Connect the model route (a session does this, with Krish's yes for the caller)

1. Control Center registers a fleet caller for this repository. That registration is Krish's yes.
2. A session that can read Control Center's `docs/app/everywhere/fleet-models.md` compares it with `_build_request` and `_parse_response` in `src/forecast_bot/model_client.py`, which are marked UNVERIFIED. If they differ, it fixes them in a pull request, with a recorded response as a test fixture.
3. Only then set the four variables and the bearer secret from the table above. `FLEET_ROUTE_SHAPE_CONFIRMED` holds the date of the check. Until it is set the client refuses to make any call.

### 6. Smoke test with the real model, still a dry run

Run workflow: `dry_run` ticked, tournament `bot-testing-area`, model route `fleet`, max questions `3`, max cost `0.10`.

Read the three reports in the artifact as if they were about to be posted under your name. This is the step where you judge whether the reasoning is good enough to publish. The last log line shows the model calls made and the cost counted.

### 7. The first real run, on the bot-testing tournament

1. Settings, Secrets and variables, Actions, Variables, New repository variable: `ALLOW_REAL_SUBMISSION` = `yes`.
2. Run workflow: untick `dry_run`, tournament `bot-testing-area`, model route `fleet`, max questions `3`, max cost `0.10`.
3. The log says `Mode: REAL SUBMISSION` and prints `POSTED <url>: <probability>` for each question.
4. On Metaculus, switch to the bot account and open those questions. The forecast is on the graph and the reasoning is in the private comments.
5. The `record` job opens a pull request named `Ledger: Metaculus run <id>`. It adds lines to `ledger/forecasts.jsonl` and nothing else. Merge it. If the job cannot open a pull request, turn on "Allow GitHub Actions to create and approve pull requests" under Settings, Actions, General, or commit the file from the run's artifact by hand.
6. Delete the `ALLOW_REAL_SUBMISSION` variable. The default is a dry run again.

### 8. The first real tournament run

Same as step 7, with the tournament changed. forecasting-tools 0.3.8 lists `minibench` for MiniBench and 33232 (`spring-futureeval-2027`) for the Spring 2027 FutureEval tournament; check the tournament's page before you type it, because the package's "current" constant still points at Fall 2026. Raise max questions and max cost on purpose, and read the cost line of step 6 first.

## ForecastBench

### Before the first round

1. Register at https://register.forecastbench.org/ . Within about a day an email gives a folder on a Google Cloud Storage bucket, the next forecast due date and an anonymous organisation name. Check you can upload a test file to the folder.
2. Dry run on a past set: Actions, ForecastBench build, Run workflow, question set `2026-12-20-llm.json`, everything else as it is. The artifact holds `out/forecastbench/dry-run/2026-12-20.dry-run-not-for-submission.1.json`, organisation `DRY RUN, NOT FOR SUBMISSION`, and the log gives coverage for market and dataset questions.

### On a forecast due date

Not ready yet. On 25 December the research step found a source for 85% of a live sample of real questions, and a round needs 95% of each type, so step 3 below would refuse. A second public source comes first (`docs/QUALITY_MANUAL.md`, Public research).

The question set appears at 00:00 UTC and the upload must land by 23:59:59 UTC the same day.

1. Set `ALLOW_REAL_SUBMISSION` to `yes`.
2. Run workflow: untick `dry_run`, question set `<due date>-llm.json`, model route `fleet`, max cost raised on purpose (a full set is about 485 model calls), and either the organisation, model organisation and model name twice, or the anonymous number.
3. The build refuses and writes no file if either question type is under 95% coverage. Missing forecasts would be scored as 0.5 by ForecastBench, so a short set is not sent.
4. Download the artifact, read the file, and upload it to your bucket folder yourself. That upload is the publication.
5. Merge the ledger pull request, then record the upload on a machine with the repository (PowerShell):

```powershell
uv run forecast-bot forecastbench mark-posted --question-set <path to the question set> --forecast-set <path to the uploaded file> --posted-at 2027-01-03T18:00:00Z
```

6. Delete the `ALLOW_REAL_SUBMISSION` variable.

Rules to keep in mind, from the ForecastBench wiki and changelog (read 2026-12-25): at most 3 sets a round and only 1 under the organisation's name; the model name cannot be changed once it has posted and a scored model cannot be removed; an anonymous set can be made public only within 10 days. A first round under the anonymous number costs nothing and commits to nothing.

## Scoring

Outcomes go in `ledger/resolutions.jsonl`, one line each, with the public page the outcome was read from (`ledger/README.md`). Then:

```powershell
uv run forecast-bot score
```

Under 30 resolved questions it says "too few resolved questions" and gives no number. Nothing fetches outcomes yet; that is the next thing to build once a real forecast exists.

## When something is off

| What you see | What it means | What to do |
|---|---|---|
| `REFUSED: dry_run is false but the repository variable ...` | One switch only | Nothing was posted. Set the variable if you meant a real run |
| `REFUSED: the fleet route's request and response shape is unverified` | Step 5 is not done | Do step 5 |
| `FAILED: ... no research source` | Wikipedia had nothing for that question | Nothing was forecast for it. A second public source is the fix |
| `... en.wikipedia.org answered HTTP 429` | Wikipedia was too busy after four slow tries | Nothing was forecast for that question. Run again later; do not remove the pause between requests |
| `FAILED: ... cost cap reached` | The run hit its cost cap | Later questions were not forecast. Raise the cap on purpose or accept fewer |
| A run posted, then the `record` job failed | Metaculus has the forecasts; the repository does not have the ledger lines | Take `forecasts.jsonl` from the run's artifact and open the pull request by hand. The next run also skips questions Metaculus says are already forecast |
| A forecast line with `dry_run: false` and no `posted` line after it | The post failed after the ledger write | Check the question on Metaculus. If the forecast is there, a session adds the posted line; if not, the next run forecasts it again |
| `forecast-bot ledger verify` fails in CI | A ledger line was changed, removed or reordered | Do not merge. Restore the file from main and add lines only |

## What no schedule costs

Metaculus bot tournaments open questions for a short time; the template bot runs every 20 minutes to catch them. A bot started by hand will miss most of them, and MiniBench more so. ForecastBench suits a hand-started bot better: one round every two weeks, a full day to answer. Adding a schedule is Krish's decision, and it would be a standing permission to publish.

## Decisions that are Krish's

1. The Metaculus bot account and its public name.
2. Whether to register for ForecastBench, the organisation name, the public model name, and whether the first rounds go under the anonymous number.
3. Registering this repository as a caller on Control Center's fleet model route, and which cheap model.
4. The cost cap for a real ForecastBench round. A full set is about 485 calls; whether that fits the caller's daily cap is in Control Center's document, not here.
5. Setting `ALLOW_REAL_SUBMISSION`, each time.
6. Whether there is ever a schedule.
7. The North Star (`docs/NORTH_STAR.md` is a proposal).
8. A licence for this repository.
9. Which tournaments to enter, and whether to apply for Metaculus's model credits.
10. Registering this repository in ai-harness's fleet list, which brings the canon block, the docs steward and the closeout fold.

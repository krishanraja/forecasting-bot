# Runbook

Status: Current
Owner: Krish Raja
Last verified: 2026-12-25 against the code on this branch, after an independent review. No step below that needs an account, a token or a model has been run yet, and no workflow has run on GitHub.

A forecast posted in public is permanent and carries Krish's name. So this runbook goes slowly: every step is a dry run until the one that is marked as the first real run.

## What exists

| Thing | What it does | Can it post? |
|---|---|---|
| `Metaculus run` workflow | Reads a tournament's open questions, researches and forecasts the binary ones, writes the ledger | Only with both switches. Then it posts a prediction and a comment for each question |
| `ForecastBench build` workflow | Downloads a question set, forecasts it, builds and checks the forecast set file | Never. It makes a file. Uploading is a person's step |
| `CI` workflow | Lint, tests, the ledger's chain, the ledger compared with the base branch's copy, quality manual, on pull requests | No |

There is no schedule. See "What no schedule costs" below.

## The two switches

1. `dry_run`, a tick box on each run, ticked by default.
2. The repository variable `ALLOW_REAL_SUBMISSION`, absent by default. Only Krish sets it, to `yes`.

A real run needs the box unticked and the variable set. With the box unticked and no variable, the run stops with `REFUSED` and does nothing.

A real run is also refused unless it is started from the default branch, the default branch has not moved since, and no earlier real run's ledger lines are still waiting in a `ledger/run-*` branch. That keeps two runs from extending the same last line of the ledger. Both workflows also share one queue, so they never run at the same time.

## Names of secrets and variables

Set in GitHub under Settings, Secrets and variables, Actions. Values are never written anywhere in this repository.

| Name | Kind | What it is | Who provides it |
|---|---|---|---|
| `METACULUS_TOKEN` | secret | The Metaculus bot account's API token | Krish, from his bot account |
| `FORECAST_BOT_FLEET_BEARER` | secret | This repository's caller bearer for Control Center's fleet model route | Control Center, once it registers this caller with Krish's yes |
| `CONTROL_CENTER_URL` | variable | Control Center's base address, https | Krish or a session |
| `FORECAST_BOT_FLEET_CALLER` | variable | The caller name Control Center registered | From the registration |
| `FORECAST_BOT_FLEET_MODEL` | variable | Optional. A model name from the route's allowed list. Left unset, the route picks its default for long text | From Control Center's fleet model document |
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
- `NO SOURCE <url>` for any question Wikipedia had nothing for. Expect some: on 25 December Wikipedia had nothing for about 3 questions in 20. The bot makes no forecast for those, on purpose, and the run is not marked failed for them.
- The summary line: `forecast` above zero and `failed for another reason 0`. One or two `refused for no source` out of five is normal today. `forecast 0`, or any `failed for another reason`, turns the run red: read the `FAILED` line above it.
- `Ledger out/dry-run/ledger.jsonl: head <64 characters>`. That is the hash of the last ledger line, printed so the public log pins it.

Download the artifact. `out/dry-run/ledger.jsonl` has one line per forecast, each with at least one Wikipedia source. `out/dry-run/reports/` has the comment that would have been posted for each question.

Nothing is on Metaculus after this step. Check the bot account to be sure.

### 5. Connect the model route (a session does this, with Krish's yes for the caller)

1. Control Center registers a fleet caller for this repository. That registration is Krish's yes.
2. The request and the answer in `_build_request` and `_parse_response` (`src/forecast_bot/model_client.py`) were compared with Control Center's `docs/app/everywhere/fleet-models.md` on 2026-12-25 and corrected. They are still marked UNVERIFIED AGAINST THE LIVE ROUTE, because no call has been made. A session reads that document again on the day, since it may have moved, and fixes any difference in a pull request.
3. Only then set the variables and the bearer secret from the table above. `FLEET_ROUTE_SHAPE_CONFIRMED` holds the date of that check. Until it is set the client refuses to make any call.
4. Know the caps before the first call. The route has its own daily cap for each caller and a monthly ceiling for the whole fleet, both in that document, and they hold whatever `max_cost_usd` says here. The workflow defaults (0.25 US dollars a run) are small on purpose. When the route answers that a cap is reached (HTTP 429), the run prints `STOPPED EARLY` and makes no further model call. A full ForecastBench round is about 485 calls and will not fit a default daily cap: it needs a bounded daily-cap allowance for this caller, until a date, which the same document describes and which is Krish's yes.

### 6. Smoke test with the real model, still a dry run

Run workflow: `dry_run` ticked, tournament `bot-testing-area`, model route `fleet`, max questions `3`, max cost `0.10`.

Read the three reports in the artifact as if they were about to be posted under your name. This is the step where you judge whether the reasoning is good enough to publish. The last log line shows the model calls made and the cost counted.

### 7. The first real run, on the bot-testing tournament

1. Settings, Secrets and variables, Actions, Variables, New repository variable: `ALLOW_REAL_SUBMISSION` = `yes`.
2. Run workflow: untick `dry_run`, tournament `bot-testing-area`, model route `fleet`, max questions `3`, max cost `0.10`.
3. The log says `Mode: REAL SUBMISSION` and prints `POSTED <url>: <probability>` for each question.
4. On Metaculus, switch to the bot account and open those questions. The forecast is on the graph and the reasoning is in the private comments.
5. The `record` job opens a pull request named `Ledger: Metaculus run <id>`. It adds lines to `ledger/forecasts.jsonl` and nothing else. Before it pushed, the job checked that the default branch's ledger is the exact start of the new file. CI does not start by itself on a pull request that a workflow opens: close the pull request and reopen it, and CI runs the same check again. Then merge it. Until it is merged, the next real run is refused, so the ledger cannot fork. If the job cannot open a pull request, turn on "Allow GitHub Actions to create and approve pull requests" under Settings, Actions, General, and open one from the `ledger/run-<id>` branch it pushed.
6. Delete the `ALLOW_REAL_SUBMISSION` variable. The default is a dry run again.

### 8. The first real tournament run

Same as step 7, with the tournament changed. forecasting-tools 0.3.8 lists `minibench` for MiniBench and 33232 (`spring-futureeval-2027`) for the Spring 2027 FutureEval tournament; check the tournament's page before you type it, because the package's "current" constant still points at Fall 2026. Raise max questions and max cost on purpose, and read the cost line of step 6 first.

## ForecastBench

### Before the first round

1. Register at https://register.forecastbench.org/ . Within about a day an email gives a folder on a Google Cloud Storage bucket, the next forecast due date and an anonymous organisation name. Check you can upload a test file to the folder.
2. Dry run on a past set, to prove the pipe: Actions, ForecastBench build, Run workflow, question set `2026-12-20-llm.json`, everything else as it is. That means fixture research and the fixture model: no Wikipedia read and no model call, done in a few minutes. The artifact holds `out/forecastbench/dry-run/2026-12-20.dry-run-not-for-submission.1.json`, organisation `DRY RUN, NOT FOR SUBMISSION`, and the log gives coverage for market and dataset questions.
3. Dry run with live research, to read real coverage: the same, with research `wikipedia`. Expect this one to end `REFUSED` with no file today: live research found a source for about 85% of questions on 25 December and a set needs 95% of each type. That refusal is the guardrail working. The run reads Wikipedia once a second, so a full set takes hours (the job allows five); set max questions to `20` for a quick reading of the `PROBLEM` and `Coverage` lines, which will also end `REFUSED`.

### On a forecast due date

Not ready yet. On 25 December the research step found a source for 85% of a live sample of real questions, and a round needs 95% of each type, so step 3 below would refuse. A second public source comes first (`docs/QUALITY_MANUAL.md`, Public research).

The question set appears at 00:00 UTC and the upload must land by 23:59:59 UTC the same day.

1. Set `ALLOW_REAL_SUBMISSION` to `yes`.
2. Run workflow from the default branch: untick `dry_run`, question set `<due date>-llm.json`, model route `fleet`, research `wikipedia` (a real build refuses fixture research), max cost raised on purpose (a full set is about 485 model calls, and the caller needs its daily-cap allowance first: step 5.4 above), and either the organisation, model organisation and model name twice, or the anonymous number.
3. The build refuses and writes no file if either question type is under 95% coverage. Missing forecasts would be scored as 0.5 by ForecastBench, so a short set is not sent.
4. Download the artifact, read the file, and upload it to your bucket folder yourself. That upload is the publication.
5. Merge the ledger pull request, then record the upload on a machine with the repository, on a new branch named `ledger/run-posted-<due date>` (PowerShell). Push that branch, open a pull request from it and merge it before the next real run; the branch name is what makes the next real run wait for it:

```powershell
uv run forecast-bot forecastbench mark-posted --question-set <path to the question set> --forecast-set <path to the uploaded file> --posted-at 2027-01-03T18:00:00Z
```

6. Delete the `ALLOW_REAL_SUBMISSION` variable.

Rules to keep in mind, from the ForecastBench wiki and changelog (read again 2026-12-25):

- At most 3 sets a round, and only 1 of them under the organisation's name.
- The model name cannot be changed once it has posted, and a scored model cannot be removed.
- Only a team's latest 3 public submissions are kept on the website. A team that has not submitted for 180 days is shown only in the datasets repository, and after 360 days not there either (Changelog, 2026-12-03).
- **An anonymous set builds no public record.** The wiki's section 6.1 says anonymous submissions "are not considered official", "do not appear on the website leaderboard", and "cannot be de-anonymized at a later date": a later named set is not joined to them. The Changelog of 2026-12-03 says the same. The `model` field of an anonymous set must not name the organisation or a model name used in public; the build refuses the first and cannot check the second.
- The two upstream pages disagree on one point. The FAQ says an anonymous submission can be changed to public "within 10 days of your submission"; section 6.1 says it cannot be done once the due date has passed. Plan on section 6.1, the stricter one, and ask ForecastBench before relying on the FAQ.

So an anonymous first round is a rehearsal only: it shows whether ForecastBench accepts the file, and nothing it scores can be claimed afterwards. A named round is what starts the public record, and its model name is permanent.

## Scoring

Outcomes go in `ledger/resolutions.jsonl`, one line each, with the public page the outcome was read from (`ledger/README.md`). Then:

```powershell
uv run forecast-bot score
```

Under 30 resolved questions it says "too few resolved questions" and gives no number. Nothing fetches outcomes yet; that is the next thing to build once a real forecast exists.

How to read the lines. `always 0.5` is given for everything, and again for ForecastBench market questions and dataset questions apart. `community prediction` is Metaculus only: the number Metaculus showed when the forecast was made. `market value at freeze` is ForecastBench market questions only: the market's value about 10 days before the due date. The model is shown that same value, so beating always 0.5 on market questions can be done by repeating it and shows no foresight. The lines that carry weight are the dataset questions and the comparison with the value at freeze. ForecastBench's own changelog (2026-11-18) says models without web search are "relatively handicapped" on this benchmark; a bot that reads only Wikipedia is close to that.

## When something is off

| What you see | What it means | What to do |
|---|---|---|
| `REFUSED: dry_run is false but the repository variable ...` | One switch only | Nothing was posted. Set the variable if you meant a real run |
| `REFUSED: the fleet route's request and response shape is unverified` | Step 5 is not done | Do step 5 |
| `NO SOURCE <url>` | Wikipedia had nothing for that question | Nothing was forecast for it, on purpose, and the run is not marked failed for it. A second public source is the fix |
| `STOPPED EARLY: ... HTTP 429` | The model route said this caller's daily cap or the fleet's monthly ceiling is reached | No further model call was made. Run again the next UTC day, or ask for the allowance in step 5.4 |
| `REFUSED: ... holds ledger lines that are not on main yet` | An earlier real run's ledger pull request is not merged | Nothing ran. Merge that pull request, then start the run again |
| `REFUSED: a real run starts from main only` or `main has moved since this run was started` | The run was started from another branch, or something merged while it was queued | Nothing ran. Start it again from the default branch |
| `WARNING ...: forecast posted and recorded, comment failed` | Metaculus took the prediction and not the comment | The forecast is live and has its posted line. Nothing to do; the reasoning is in the run's artifact |
| `... en.wikipedia.org answered HTTP 429` | Wikipedia was too busy after four slow tries | Nothing was forecast for that question. Run again later; do not remove the pause between requests |
| `FAILED: ... cost cap reached` | The run hit its cost cap | Later questions were not forecast. Raise the cap on purpose or accept fewer |
| A run posted, then the `record` job failed | Metaculus has the forecasts; the repository does not have the ledger lines | Do not start another real run. Take `forecasts.jsonl` from the run's artifact (kept 90 days), check it with `uv run forecast-bot ledger check-append --base ledger/forecasts.jsonl --ledger <the artifact's file>`, and open the pull request by hand. If that check fails, the default branch's ledger changed underneath the run: stop and ask a session, because the lines cannot be added without a tool that does not exist yet |
| A forecast line with `dry_run: false` and no `posted` line after it | The post failed, or the run died between the post and the next line | Check the question on Metaculus. If no forecast is there, the next run forecasts it again. If one is there, record it (PowerShell): `uv run forecast-bot ledger mark-posted --question-id <id> --probability <as Metaculus shows it> --posted-at <UTC time>`, commit the ledger on a branch named `ledger/run-posted-<id>` and merge its pull request before the next real run. It refuses if the number does not match the ledger |
| `forecast-bot ledger verify` or the step `The ledger only grows` fails in CI | A ledger line was changed, moved or removed, or the file no longer starts with the base branch's copy | Do not merge. Restore the file from main and add lines only |

## What no schedule costs

Metaculus bot tournaments open questions for a short time; the template bot runs every 20 minutes to catch them. A bot started by hand will miss most of them, and MiniBench more so. ForecastBench suits a hand-started bot better: one round every two weeks, a full day to answer. Adding a schedule is Krish's decision, and it would be a standing permission to publish.

## Decisions that are Krish's

1. The Metaculus bot account and its public name.
2. Whether to register for ForecastBench, the organisation name, the public model name, and whether to spend a round on an anonymous rehearsal, which builds no public record and cannot be claimed later.
3. Registering this repository as a caller on Control Center's fleet model route, and which cheap model.
4. The cost cap for a real ForecastBench round, and the daily-cap allowance on Control Center's route that a full set of about 485 calls needs (step 5.4).
5. Setting `ALLOW_REAL_SUBMISSION`, each time.
6. Whether there is ever a schedule.
7. The North Star (`docs/NORTH_STAR.md` is a proposal).
8. A licence for this repository.
9. Which tournaments to enter, and whether to apply for Metaculus's model credits.
10. Registering this repository in ai-harness's fleet list, which brings the canon block, the docs steward and the closeout fold.

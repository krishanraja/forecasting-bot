# Runbook

Status: Current
Owner: Krish Raja
Last verified: 2026-12-25 against the code on this branch, after an independent review and two repair passes. No step below that needs an account, a token or a model has been run yet, and no workflow has run on GitHub.

A forecast posted in public is permanent and carries Krish's name. So this runbook goes slowly: every step is a dry run until the one that is marked as the first real run.

## What exists

| Thing | What it does | Can it post? |
|---|---|---|
| `Metaculus run` workflow | Reads a tournament's open questions, researches and forecasts the binary ones, writes the ledger | Only with both switches. Then it posts a prediction and a comment for each question |
| `ForecastBench build` workflow | Downloads a question set, forecasts it, builds and checks the forecast set file | Never. It makes a file. Uploading is a person's step |
| `Compare with the crowd` workflow | Forecasts questions a real-money market has already priced, with plain and with planned research, and says how far apart they are | Never. It has no posting switch |
| `Read daily` workflow | Every day at 05:37 UTC, reads the newest ForecastBench questions, their live prices and the public research sources, and says how many answered | Never. It makes no forecast and no model call, and holds no secret |
| `CI` workflow | Lint, tests, the ledger's chain, the ledger compared with the base branch's copy, quality manual, on pull requests | No |

Only `Read daily` has a schedule, and it only reads. See "The daily reading" and "What no forecasting schedule costs" below.

## The two switches

1. `dry_run`, a tick box on each run, ticked by default.
2. The repository variable `ALLOW_REAL_SUBMISSION`, absent by default. Only Krish sets it, to `yes`.

A real run needs the box unticked and the variable set. With the box unticked and no variable, the run stops with `REFUSED` and does nothing.

There is a third switch, for spending, and it is apart from the two above: the repository variable `ALLOW_PAID_MODEL_CALLS`, absent by default. Any run with model route `fleet` is a paid model call, in a dry run too. Unless the variable is exactly `true`, such a run stops with `REFUSED`, names the variable, and makes no model call. `ALLOW_REAL_SUBMISSION` does not stand in for it, and it does not stand in for `ALLOW_REAL_SUBMISSION`.

A real run is also refused unless it is started from the default branch, the default branch has not moved since, and no earlier real run's ledger lines are still waiting in a `ledger/run-*` branch. That keeps two runs from extending the same last line of the ledger. The two workflows that can post also share one queue, so they never run at the same time.

## Names of secrets and variables

Set in GitHub under Settings, Secrets and variables, Actions. Values are never written anywhere in this repository.

| Name | Kind | What it is | Who provides it |
|---|---|---|---|
| `METACULUS_TOKEN` | secret | The Metaculus bot account's API token | Krish, from his bot account |
| `FLEET_MODEL_TOKEN` | secret | This repository's caller token for Control Center's fleet model route. It is sent as `Authorization: Bearer <FLEET_MODEL_TOKEN>` | Control Center, once it registers the caller `forecasting-bot` with Krish's yes |
| `CONTROL_CENTER_URL` | variable | Control Center's base address, https | Krish or a session |
| `FORECAST_BOT_FLEET_MODEL` | variable | Optional. A model name from the route's allowed list. Left unset, the route picks its default for long text | From Control Center's fleet model document |
| `FLEET_ROUTE_SHAPE_CONFIRMED` | variable | The date someone last checked this client against that document | Whoever checked, see step 5 |
| `ALLOW_PAID_MODEL_CALLS` | variable | Exactly `true` allows a run on the fleet route, which costs money in a dry run too | Krish only |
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

1. Control Center registers the fleet caller for this repository. The caller name is exactly `forecasting-bot`: it is fixed in the code and is part of the address, `POST {CONTROL_CENTER_URL}/api/models/forecasting-bot`. That registration is Krish's yes.
2. The request and the answer in `_build_request` and `_parse_response` (`src/forecast_bot/model_client.py`) were confirmed against Control Center's `docs/app/everywhere/fleet-models.md` on 2026-12-25: the request is `{job, system, user, max_tokens, json, label, model}` with job `draft`, and the answer is `{ok, model, text, usage, cost_usd}`. The first live calls were made on 2026-12-27 and the route answered both. A session reads that document again on the day, since it may have moved, and fixes any difference in a pull request.
3. Only then set the variables and the secret `FLEET_MODEL_TOKEN` from the table above. `FLEET_ROUTE_SHAPE_CONFIRMED` holds the date of that check. Until it is set the client refuses to make any call.
4. Krish sets `ALLOW_PAID_MODEL_CALLS` to `true` for as long as he wants runs on the fleet route to spend, and deletes it afterwards. Without it every `fleet` run is refused before any model call, the dry run of step 6 included.
5. Know the caps before the first call. The route has its own daily cap for each caller and a monthly ceiling for the whole fleet, both in that document, and they hold whatever `max_cost_usd` says here. The workflow defaults (0.25 US dollars a run) are small on purpose. The run's own cost cap counts the `cost_usd` the route reports for each call. When the route answers that a cap is reached (HTTP 429), the run prints `STOPPED EARLY` and makes no further model call. A provider failure (HTTP 502) is tried once more, then that question fails; nothing else is tried again. A full ForecastBench round is about 485 calls and will not fit a default daily cap: it needs a bounded daily-cap allowance for this caller, until a date, which the same document describes and which is Krish's yes.

### 6. Smoke test with the real model, still a dry run

Run workflow: `dry_run` ticked, tournament `bot-testing-area`, model route `fleet`, max questions `3`, max cost `0.10`. This is the first live call, and it spends money, so it needs `ALLOW_PAID_MODEL_CALLS` (step 5.4).

If the log says `the reply has no line of the form`, the model answered but its answer line could not be read. The whole reply is in the artifact under `out/dry-run/reports/unread/`.

Read the three reports in the artifact as if they were about to be posted under your name. This is the step where you judge whether the reasoning is good enough to publish. The last log line shows the model calls made and the cost counted.

### 6a. Compare with the crowd, before any real run

Actions, Compare with the crowd, Run workflow: model route `fleet`, everything else as it is. It spends money, so it needs `ALLOW_PAID_MODEL_CALLS` (step 5.4): about 75 calls, 0.20 US dollars at most. The log and `report.md` in the artifact say `PASSED`, `NOT PASSED` or `TOO FEW`, and list the worst answers first. Do not go on to step 7 without a `PASSED` (`docs/QUALITY_MANUAL.md`, The comparison with the crowd).

Planned research asks the model twice for each question, so a `fleet` run costs about twice what it did before 27 December.

### 7. The first real run, on the bot-testing tournament

1. Settings, Secrets and variables, Actions, Variables, New repository variable: `ALLOW_REAL_SUBMISSION` = `yes`.
2. Run workflow: untick `dry_run`, tournament `bot-testing-area`, model route `fleet`, max questions `3`, max cost `0.10`.
3. The log says `Mode: REAL SUBMISSION` and prints `POSTED <url>: <probability>` for each question.
4. On Metaculus, switch to the bot account and open those questions. The forecast is on the graph and the reasoning is in the private comments.
5. The `record` job opens a pull request named `Ledger: Metaculus run <id>`. It adds lines to `ledger/forecasts.jsonl` and nothing else. Before it pushed, the job checked that the default branch's ledger is the exact start of the new file. CI does not start by itself on a pull request that a workflow opens: close the pull request and reopen it, and CI runs the same check again. Then merge it. Until it is merged, the next real run is refused, so the ledger cannot fork. If the job cannot open a pull request, turn on "Allow GitHub Actions to create and approve pull requests" under Settings, Actions, General, and open one from the `ledger/run-<id>` branch it pushed.
6. Delete the `ALLOW_REAL_SUBMISSION` variable. The default is a dry run again. Delete `ALLOW_PAID_MODEL_CALLS` too unless another paid run is planned.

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
2. Run workflow from the default branch: untick `dry_run`, question set `<due date>-llm.json`, model route `fleet`, research `wikipedia` (a real build refuses fixture research), max cost raised on purpose (a full set is about 485 model calls, and the caller needs its daily-cap allowance and `ALLOW_PAID_MODEL_CALLS` first: steps 5.4 and 5.5 above), and either the organisation, model organisation and model name twice, or the anonymous number.
3. The build refuses and writes no file if either question type is under 95% coverage. Missing forecasts would be scored as 0.5 by ForecastBench, so a short set is not sent.
4. Download the artifact, read the file, and upload it to your bucket folder yourself. That upload is the publication.
5. Merge the ledger pull request, then record the upload on a machine with the repository, on a new branch named `ledger/run-posted-<due date>` (PowerShell). The command checks every forecast in the file against the ledger before it writes anything, and marks all of them or none: if one does not match, it says which, exits with `REFUSED` and leaves the ledger as it was.

```powershell
git switch -c ledger/run-posted-<due date>
uv run forecast-bot forecastbench mark-posted --question-set <path to the question set> --forecast-set <path to the uploaded file> --posted-at 2027-01-03T18:00:00Z
git add ledger/forecasts.jsonl
git commit -m "Record the ForecastBench upload of <due date> as posted"
git push -u origin ledger/run-posted-<due date>
```

   Then open a pull request from that branch into the default branch and merge it once CI is green. The result is never pushed straight to the default branch. The branch name is what makes the next real run wait for it.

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

`forecast-bot forecastbench validate` checks a forecast set file by hand. It holds the file to the same 95% coverage the build does, and exits with `REFUSED` for a set that is well formed and too short.

Under 30 resolved questions it says "too few resolved questions" and gives no number.

The report also says how many forecasts had no outcome, because those are left out of every figure. A forecast is due when it has an outcome, or when the date it carries has passed (a ForecastBench dataset question's resolution date, a Metaculus question's scheduled resolution date, a ForecastBench market's close date). When more than 10% of the due forecasts have no outcome the report gives no skill figure at all: add the missing outcomes first. A forecast that carries no date cannot be told to be due, and is counted apart. The report also notes that questions which hang on the same event, market or week move together, so the interval it prints is too narrow. Nothing fetches outcomes yet; that is the next thing to build once a real forecast exists.

How to read the lines. `always 0.5` is given for everything, and again for ForecastBench market questions and dataset questions apart. `community prediction` is Metaculus only: the number Metaculus showed when the forecast was made. `market value at freeze` is ForecastBench market questions only: the market's value about 10 days before the due date. The model is shown that same value, so beating always 0.5 on market questions can be done by repeating it and shows no foresight. The lines that carry weight are the dataset questions and the comparison with the value at freeze. ForecastBench's own changelog (2026-11-18) says models without web search are "relatively handicapped" on this benchmark; a bot that reads only Wikipedia is close to that.

## When something is off

| What you see | What it means | What to do |
|---|---|---|
| `REFUSED: dry_run is false but the repository variable ...` | One switch only | Nothing was posted. Set the variable if you meant a real run |
| `REFUSED: the fleet route costs money on every call ... ALLOW_PAID_MODEL_CALLS is missing` | A `fleet` run was started without the spending switch | No model call was made. Krish sets the variable to `true` if he means to spend (step 5.4) |
| `REFUSED: the fleet route stays shut until the variable FLEET_ROUTE_SHAPE_CONFIRMED ...` | Step 5 is not done | Do step 5 |
| `the fleet route answered HTTP 401` or `HTTP 404` | The route did not accept `FLEET_MODEL_TOKEN`, or does not know the caller `forecasting-bot` | No reply was used. Check the registration in Control Center; the answer's body is never printed |
| `the fleet route answered HTTP 502 ... on each of 2 tries` | The model provider failed twice | That question was not forecast. Run again later |
| `Metaculus did not take the forecast (HTTP <code>)` or `Metaculus could not be read (HTTP <code>)` | Metaculus refused or failed. Only the status code is printed, never its answer | Nothing was posted for that question. Check the token and the tournament, then run again |
| `NO SOURCE <url>` | Wikipedia had nothing for that question | Nothing was forecast for it, on purpose, and the run is not marked failed for it |
| `STOPPED EARLY: ... HTTP 429` | The model route said this caller's daily cap or the fleet's monthly ceiling is reached | No further model call was made. Run again the next UTC day, or ask for the allowance in step 5.5 |
| `REFUSED: ... holds ledger lines that are not on main yet` | An earlier real run's ledger pull request is not merged | Nothing ran. Merge that pull request, then start the run again |
| `REFUSED: a real run starts from main only` or `main has moved since this run was started` | The run was started from another branch, or something merged while it was queued | Nothing ran. Start it again from the default branch |
| `WARNING ...: forecast posted and recorded, comment failed` | Metaculus took the prediction and not the comment | The forecast is live and has its posted line. Nothing to do; the reasoning is in the run's artifact |
| `... en.wikipedia.org answered HTTP 429` | Wikipedia was too busy after four slow tries | Nothing was forecast for that question. Run again later; do not remove the pause between requests |
| `FAILED: ... cost cap reached` | The run hit its cost cap | Later questions were not forecast. Raise the cap on purpose or accept fewer |
| A run posted, then the `record` job failed | Metaculus has the forecasts; the repository does not have the ledger lines | Do not start another real run. Take `forecasts.jsonl` from the run's artifact (kept 90 days), check it with `uv run forecast-bot ledger check-append --base ledger/forecasts.jsonl --ledger <the artifact's file>`, and open the pull request by hand. If that check fails, the default branch's ledger changed underneath the run: stop and ask a session, because the lines cannot be added without a tool that does not exist yet |
| A forecast line with `dry_run: false` and no `posted` line after it | The post failed, or the run died between the post and the next line | Check the question on Metaculus. If no forecast is there, the next run forecasts it again. If one is there, record it (PowerShell): `uv run forecast-bot ledger mark-posted --question-id <id> --probability <as Metaculus shows it> --posted-at <UTC time>`. It refuses if the number does not match the ledger. Commit the ledger on a new branch named `ledger/run-posted-<id>`, push the branch, open a pull request from it and merge that before the next real run; never push the result straight to the default branch |
| `forecast-bot ledger verify` or the step `The ledger only grows` fails in CI | A ledger line was changed, moved or removed, or the file no longer starts with the base branch's copy | Do not merge. Restore the file from main and add lines only |

## The daily reading

`Read daily` runs at 05:37 UTC (GitHub may start it late) and can be started by hand from the Actions tab. It has no fields to fill in. On this computer: `uv run forecast-bot read-daily`, which writes `out/read-daily/summary.md` and `out/read-daily/reading.json`. On GitHub the same two files are kept with the run for 30 days, and the summary is shown on the run's page. Nothing is committed.

It counts each read once, as one of four things: **read** (something usable came back), **empty** (the source answered and had nothing), **refused** (no answer, or an answer that is not data) and **stale** (the newest entry is too old). Only the first counts. The run is red when under 90% of the expected sources were read, when any one source gave nothing at all, or when no questions were read.

| What you see | What it means | What to do |
|---|---|---|
| `Wikipedia articles ... refused`, with `HTTP 429` or `too-busy` | Wikipedia is refusing the shared address the run came from | Nothing, if it is one day. If it lasts a week, a named contact in the reader's introduction is what Wikipedia asks for (decision 12) |
| `nothing was read from: European Central Bank`, `could not be read` | The bank's service did not answer within two minutes, nor again when the list was asked for in two halves | Nothing, if it is one day. The service was slow when it was measured on 28 December 2026 |
| `the question set was not read`, or a stale set | ForecastBench has moved its files or is late with a round | Look at its datasets repository, then have a session change `src/forecast_bot/crowd.py` |
| `a shape this code does not know` | A source changed its answers | A session reads the source by hand and records a new fixture |
| No run at all for some days | GitHub stops schedules in a public repository after 60 days with no commits | Press Enable on the workflow's page |

## What no forecasting schedule costs

Metaculus bot tournaments open questions for a short time; the template bot runs every 20 minutes to catch them. A bot started by hand will miss most of them, and MiniBench more so. ForecastBench suits a hand-started bot better: one round every two weeks, a full day to answer. Adding a schedule that forecasts is Krish's decision, and it would be a standing permission to publish. The daily reading is not that: it was allowed on 28 December 2026 for reading only.

## Decisions that are Krish's

1. The Metaculus bot account and its public name.
2. Whether to register for ForecastBench, the organisation name, the public model name, and whether to spend a round on an anonymous rehearsal, which builds no public record and cannot be claimed later.
3. Registering this repository as the caller `forecasting-bot` on Control Center's fleet model route, and which cheap model.
4. The cost cap for a real ForecastBench round, and the daily-cap allowance on Control Center's route that a full set of about 485 calls needs (step 5.5).
5. Setting `ALLOW_REAL_SUBMISSION`, each time, and setting `ALLOW_PAID_MODEL_CALLS` for as long as runs on the fleet route may spend.
6. Whether there is ever a schedule that forecasts. He has ruled on reading only: once a day, no forecast, no paid model call (28 December 2026).
7. The North Star (`docs/NORTH_STAR.md` is a proposal).
8. A licence for this repository.
9. Which tournaments to enter, and whether to apply for Metaculus's model credits.
10. Registering this repository in ai-harness's fleet list, which brings the canon block, the docs steward and the closeout fold.
11. Whether a public repository should name private systems (Control Center, the private observatory, ai-harness) in its documents and code comments at all. Today it names them and copies nothing from them. This was review finding 13 and it is left as it was, for Krish to rule on.
12. Whether the reader may introduce itself with this repository's public address. Wikipedia asks automated readers for a way to reach their owner and limits those that give none. The address carries his name, so no session adds it without his yes.

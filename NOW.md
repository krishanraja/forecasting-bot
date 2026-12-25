---
repo: krishanraja/forecasting-bot
product: forecasting-bot
as_of: 2026-12-25
lifecycle: building
production_url: none
state_doc: README.md
history_log: docs/history/LOG.md
truth_files: [docs/NORTH_STAR.md, src/forecast_bot/config.py]
authority_order: [AGENTS.md, docs/NORTH_STAR.md, README.md, docs/RUNBOOK.md]
steward: https://github.com/krishanraja/ai-harness/blob/main/docs/steward/RUNBOOK.md
never_publish: [secret values, anything from the private AI observatory]
---

# forecasting-bot: where it is right now

## What it is

A public forecasting bot whose every forecast is dated, kept in an append-only ledger and scored by a third party, so the record cannot be argued with. It forecasts binary questions on Metaculus bot tournaments and ForecastBench.

## Who it is for and why it matters for Mindmake

It is for a leader deciding whether to trust what Krish says is coming. It is the public counterpart of the private AI observatory: the observatory's calls stay internal, and this record is scored in the open by people who do not work for him. Today it proves nothing, because nothing has been posted.

## Where it is right now (as of 2026-12-25)

**No North Star number is set.** `docs/NORTH_STAR.md` holds a proposal for Krish; until he rules there is no target, ladder or urgency, and no state line is written as if there were.

- **Built, reviewed once and repaired twice; tested offline; never run for real.** 325 tests pass with no network and no key. No Metaculus account, token, ForecastBench registration, model call or posted forecast exists.
- **Nothing can post by accident.** There is no schedule. Both workflows start by hand with `dry_run` ticked, and a real run also needs the variable `ALLOW_REAL_SUBMISSION`, which is absent (`tests/test_repository_walls.py`). Nothing can spend by accident either: any run on the fleet model route, a dry run too, is refused unless the variable `ALLOW_PAID_MODEL_CALLS` is exactly `true`, and it is absent.
- **The model route is not connected.** The bot holds no provider key. Its fleet route client (caller `forecasting-bot`, secret `FLEET_MODEL_TOKEN`) was confirmed against Control Center's fleet model document on 25 December. The first live call is still unproven: it has never made a call, and it refuses to until the variable `FLEET_ROUTE_SHAPE_CONFIRMED` is set (`src/forecast_bot/model_client.py`). A full ForecastBench round needs a daily-cap allowance on that route first.
- **The ledger is append-only against the default branch, not only against itself.** CI and the `record` job both check that the earlier copy is the exact start of the new one, and a real run is refused while an earlier run's lines are unmerged (`ledger/README.md`).
- **The record will prove less than it looks at first.** ForecastBench market questions come with a 10-day-old market value that the model is shown, so beating always-0.5 there shows no foresight; the scorer reports them apart. An anonymous ForecastBench round builds no public record and cannot be claimed later.
- **ForecastBench sets build and validate against real question sets.** The reader took five real sets (485 to 500 questions) and a 1,484-forecast dry-run set for the round due 2026-12-20 passed the validator, with the fixture model.
- **The Metaculus path has only met hand-made questions.** The first dry run with a token is the first meeting with a real one.
- **Research is Wikipedia only, and it is the weak part.** A live read of 20 real ForecastBench questions on 25 December found a source for 17 (85%), and Wikipedia answered 429 (too many requests) often enough that the 20 took about 8 minutes. A round needs 95% of each question type, so a real ForecastBench build would be refused today. That is the guardrail working, and a second public source is the fix.

## What changed recently

- 2026-12-25 **First build.** The bot, the ledger, the scorer, the ForecastBench reader, builder and validator, the two hand-started workflows and the documents. The design choice that matters: the forecasting-tools parent class is never allowed to post; this repository's subclass writes the ledger line and only then posts, and a test reads the ledger at the moment of the post to prove the order. 22 planted faults, one for each guardrail and wall, each failed a test.
- 2026-12-25 **Review and repair.** An independent review found that the ledger could be shortened or rebuilt and still pass its chain check, that two real runs could fork it, that a half-finished post went unrecorded, that the fleet route request used the wrong field, and that two runbook steps would not work as written. Each is fixed with a test that fails without the fix; the runbook's ForecastBench advice now follows the wiki as it reads today. The reviewer planted 44 faults and 39 failed a test.
- 2026-12-25 **Second repair.** The review's findings 9 to 15 reached a second pass. The five walls with no test each have one. A dry run on the fleet route can no longer spend without its own variable. `forecastbench validate` refuses a set under coverage, marking a set posted is all or none, the scorer says how many forecasts had no outcome and gives no figure when over 10% of due ones lack one, a refused Metaculus request no longer prints its answer, research refuses a redirect off its host, every action is pinned to a commit, and the prompt carries the close date (method-v2). 49 faults planted one at a time in a scratch copy each turned a test red.

## What is next and what is waiting on Krish

- Next (2026-12-25): Krish creates the Metaculus bot account, adds its token as the secret `METACULUS_TOKEN`, and starts the `Metaculus run` workflow with every field left as it is (`docs/RUNBOOK.md`, steps 2 to 4). Proof: the run's log says `Mode: dry run, nothing is posted` and `Questions read` above zero, its artifact holds a ledger line per forecast, and the bot account on Metaculus shows no forecast.
- Hold: a real ForecastBench round. Way out: a session adds a second public research source with a recorded fixture, then reads coverage on a full dry run with live research.
- Hold: real forecasts on either platform. Way out: Control Center registers the caller `forecasting-bot` with Krish's yes, Krish sets `ALLOW_PAID_MODEL_CALLS`, a session reads the route's document again and makes one dry-run call (runbook steps 5 and 6).
- Waiting on Krish: the eleven decisions listed at the end of `docs/RUNBOOK.md`, the North Star among them.
- North Star check (2026-12-25): recalibration proposed. No North Star is set; `docs/NORTH_STAR.md` proposes 300 resolved, third-party-scored questions beating always-0.5 by 28 June 2027, and Krish decides.

## Read next

- [AGENTS.md](AGENTS.md): the rules, the walls first.
- [docs/NORTH_STAR.md](docs/NORTH_STAR.md): the proposal, and what Krish decides.
- [README.md](README.md): how it works and how to run it offline.
- [docs/RUNBOOK.md](docs/RUNBOOK.md): the first-run sequence, the names of secrets and variables, what to do when something is off.
- [docs/QUALITY_MANUAL.md](docs/QUALITY_MANUAL.md): what good means for each part and its last reading.
- [ledger/README.md](ledger/README.md): the ledger format.

## Do not trust

Nothing at the moment.

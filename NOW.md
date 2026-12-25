---
repo: krishanraja/forecasting-bot
product: forecasting-bot
as_of: 2026-12-25
head: 6585264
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

- **Built and tested offline; never run for real.** 162 tests pass with no network and no key. No Metaculus account, token, ForecastBench registration, model call or posted forecast exists.
- **Nothing can post by accident.** There is no schedule. Both workflows start by hand with `dry_run` ticked, and a real run also needs the variable `ALLOW_REAL_SUBMISSION`, which is absent (`tests/test_repository_walls.py`).
- **The model route is not connected.** The bot holds no provider key. Its fleet route client is marked UNVERIFIED and refuses to call until someone checks it against Control Center's fleet model document (`src/forecast_bot/model_client.py`).
- **ForecastBench sets build and validate against real question sets.** The reader took five real sets (485 to 500 questions) and a 1,484-forecast dry-run set for the round due 2026-12-20 passed the validator, with the fixture model.
- **The Metaculus path has only met hand-made questions.** The first dry run with a token is the first meeting with a real one.
- **Research is Wikipedia only, and it is the weak part.** A live read of 20 real ForecastBench questions on 25 December found a source for 17 (85%), and Wikipedia answered 429 (too many requests) often enough that the 20 took about 8 minutes. A round needs 95% of each question type, so a real ForecastBench build would be refused today. That is the guardrail working, and a second public source is the fix.

## What changed recently

- 2026-12-25 **First build.** The bot, the ledger, the scorer, the ForecastBench reader, builder and validator, the two hand-started workflows and the documents. The design choice that matters: the forecasting-tools parent class is never allowed to post; this repository's subclass writes the ledger line and only then posts, and a test reads the ledger at the moment of the post to prove the order. 22 planted faults, one for each guardrail and wall, each failed a test.

## What is next and what is waiting on Krish

- Next (2026-12-25): Krish creates the Metaculus bot account, adds its token as the secret `METACULUS_TOKEN`, and starts the `Metaculus run` workflow with every field left as it is (`docs/RUNBOOK.md`, steps 2 to 4). Proof: the run's log says `Mode: dry run, nothing is posted` and `Questions read` above zero, its artifact holds a ledger line per forecast, and the bot account on Metaculus shows no forecast.
- Hold: a real ForecastBench round. Way out: a session adds a second public research source with a recorded fixture, then reads coverage on a full dry run with live research.
- Hold: real forecasts on either platform. Way out: a session checks the fleet route client against Control Center's document and Control Center registers this caller with Krish's yes (runbook step 5).
- Waiting on Krish: the ten decisions listed at the end of `docs/RUNBOOK.md`, the North Star among them.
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

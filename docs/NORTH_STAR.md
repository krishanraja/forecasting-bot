# North Star: a PROPOSAL for Krish

Status: **proposed, not set.** Written by Claude on 2026-12-25 and amended the same day after an independent review (see "What weakens it"). Only Krish sets it. Until he does, this repository has no North Star, no ladder and no urgency.

Owner: Krish Raja

Serves: the purpose's "I see what is coming before it is obvious and make it legible to people while it still counts", by putting dated forecasts where a third party scores them.

## The candidate

By Monday 28 June 2027, at least 300 questions with a posted forecast have resolved and been scored by a third party, and on those questions the bot's mean Brier score is lower than always saying 0.5, with the whole 90% seeded bootstrap interval below zero.

## The number, as it would be written if he sets it

The fence below is plain `yaml` on purpose, so nothing reads it as a set number.

```yaml
metric: "Questions with a publicly posted forecast that have resolved and been scored by a third party, counted once the bot's mean Brier on them beats always-0.5 with the whole 90% interval below zero"
unit: questions
direction: up
target: 300
deadline: 2027-06-28
ladder_shape: milestone
source: "ledger/forecasts.jsonl and ledger/resolutions.jsonl, scored by src/forecast_bot/scorer.py; checked against the Metaculus bot leaderboard and the ForecastBench leaderboard"
status: proposed
ladder: pending-baseline
```

## Why this one

- **It can only be earned.** A posted forecast cannot be edited and the outcome is someone else's to declare. The count rises only when a question resolves.
- **Volume alone would be too easy.** One ForecastBench round asks about 485 questions, so a count on its own could be reached in weeks by a bot that says 0.5 to everything. The condition, beat 0.5 with the interval clear of zero, is the least a public record has to show before it is worth pointing at.
- **300 is where the interval starts to mean something.** The scorer refuses to speak under 30 resolved questions. At a few hundred, a real edge over 0.5 shows and a lucky streak does not.
- **The date.** ForecastBench puts a model on its tournament leaderboard no sooner than 50 days after a round, and only once 225 dataset and 50 market questions have resolved (its FAQ, read 2026-12-25). Six months leaves room for the accounts, a first round and its resolutions.

## What it does not claim

It does not say the bot beats the crowd. Beating the community prediction or the market price is the stronger claim, and the scorer already reports it beside this one wherever the platform gives a number: on Metaculus the community prediction when the forecast was made, on ForecastBench market questions the market's value when the set was frozen, about 10 days before the due date. A cheap model reading Wikipedia is unlikely to clear that bar yet, and a target nobody expects to hit teaches nothing.

## What weakens it

- **Half of a ForecastBench round can be passed by copying.** Each market question comes with the market's value from about 10 days earlier, and the bot shows that value to the model. A bot that repeats it beats always 0.5 on market questions with no foresight. So "beats always 0.5" means something on ForecastBench dataset questions and on Metaculus questions, and little on ForecastBench market questions. The scorer reports the three apart. If Krish sets this number, he may want the 300 to count dataset and Metaculus questions only, or to hold market questions to the value at freeze instead.
- **An anonymous round does not count.** ForecastBench does not treat anonymous sets as official, does not show them on its website, and cannot join them to a named set later (wiki section 6.1; Changelog, 2026-12-03). Only named rounds build the record this number counts, and a named model's name is permanent.
- **The research is thin.** ForecastBench's Changelog of 2026-11-18 says models without web search are "relatively handicapped" on the benchmark. Reading Wikipedia alone is close to that.

## The sharper alternative

Set the bar at the crowd from the start: the same 300 questions, with mean Brier lower than the community prediction (Metaculus) or the market's value at freeze (ForecastBench market questions). It is the claim that would matter most to a leader. The cost is a long stretch of reading "not distinguishable" or "worse" in public while the method improves.

## What Krish decides

The metric, the target, the date, the shape, and whether the bar is 0.5 or the crowd. When he rules, a session writes the block with the `north-star-metric` fence, rewrites the `north-star` block in `AGENTS.md`, and adds the state line to `NOW.md`.

# North Star: a PROPOSAL for Krish

Status: **proposed, not set.** Written by Claude on 2026-12-25. Only Krish sets it. Until he does, this repository has no North Star, no ladder and no urgency.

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

It does not say the bot beats the crowd. Beating the community prediction or the market price is the stronger claim, and the scorer already reports it beside this one wherever the platform shows its number at forecast time. A cheap model reading Wikipedia is unlikely to clear that bar yet, and a target nobody expects to hit teaches nothing.

## The sharper alternative

Set the bar at the crowd from the start: the same 300 questions, with mean Brier lower than the community or market number at forecast time. It is the claim that would matter most to a leader. The cost is a long stretch of reading "not distinguishable" or "worse" in public while the method improves.

## What Krish decides

The metric, the target, the date, the shape, and whether the bar is 0.5 or the crowd. When he rules, a session writes the block with the `north-star-metric` fence, rewrites the `north-star` block in `AGENTS.md`, and adds the state line to `NOW.md`.

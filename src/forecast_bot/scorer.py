"""Scores the ledger against outcomes.

Brier score: the squared miss between the probability and what happened (0 or 1). Lower is better; always
saying 0.5 scores 0.25. The bot is compared with baselines on exactly the same questions:

  always 0.5        the forecaster who knows nothing. Given for everything, and again for ForecastBench market
                    questions and ForecastBench dataset questions apart, because they are different tests.
  community         Metaculus only: the community prediction Metaculus showed when the forecast was made.
  value at freeze   ForecastBench market questions only: the market's value when the question set was frozen,
                    about 10 days before the forecast due date. It is NOT a price at forecast time. The model
                    is shown this same value in its prompt, so a bot that repeats it beats always 0.5 on market
                    questions with no foresight at all. Beating always 0.5 on market questions therefore proves
                    little; the comparisons that carry weight are this one and the dataset questions.

The interval is a seeded paired bootstrap on the difference in mean Brier (bot minus baseline; below zero means
the bot did better). Each draw resamples whole questions, so the several dated forecasts of one ForecastBench
dataset question move together. The same seed gives the same interval.

Under MIN_RESOLVED_TO_SCORE resolved questions the scorer says "too few resolved questions" and gives no
interval and no verdict.
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import config
from .ledger import Key, Ledger

TOO_FEW = "too few resolved questions"
FORECASTBENCH = "forecastbench"
ALWAYS_HALF = "always 0.5"
COMMUNITY = "community prediction"  # Metaculus, at the moment the forecast was made
FREEZE_VALUE = "market value at freeze, about 10 days before the due date (ForecastBench market questions)"
FREEZE_NOTE = (
    "Note: the value at freeze is shown to the model in its prompt. Beating always 0.5 on ForecastBench market "
    "questions can be done by repeating it, and shows no foresight."
)


def brier(p: float, outcome: int) -> float:
    if outcome not in (0, 1) or isinstance(outcome, bool):
        raise ValueError(f"outcome must be 0 or 1: {outcome!r}")
    if not 0.0 <= p <= 1.0:
        raise ValueError(f"not a probability: {p!r}")
    return (p - outcome) ** 2


@dataclass(frozen=True)
class Scored:
    cluster: str  # platform and question id; all dated forecasts of one question share it
    p: float
    baseline_p: float
    outcome: int


@dataclass(frozen=True)
class Comparison:
    baseline: str
    resolved_questions: int
    resolved_forecasts: int
    verdict: str  # "too few resolved questions", or a plain sentence
    brier: float | None = None
    baseline_brier: float | None = None
    difference: float | None = None
    lower: float | None = None
    upper: float | None = None
    level: float | None = None
    iterations: int | None = None
    seed: str | None = None


def _rng(seed: str) -> random.Random:
    return random.Random(int.from_bytes(hashlib.sha256(seed.encode("utf-8")).digest()[:8], "big"))


def _percentile(sorted_values: list[float], q: float) -> float:
    position = q * (len(sorted_values) - 1)
    low, high = int(position), min(int(position) + 1, len(sorted_values) - 1)
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (position - low)


def paired_bootstrap(rows: list[Scored], *, iterations: int, seed: str, level: float) -> tuple[float, float]:
    """Percentile interval on mean(bot Brier) minus mean(baseline Brier), resampling whole clusters."""
    if not rows:
        raise ValueError("nothing to bootstrap")
    if iterations < 1 or not 0 < level < 1:
        raise ValueError("iterations must be 1 or more and level between 0 and 1")
    sums: dict[str, list[float]] = {}
    for row in rows:
        total = sums.setdefault(row.cluster, [0.0, 0.0, 0.0])
        total[0] += 1
        total[1] += brier(row.p, row.outcome)
        total[2] += brier(row.baseline_p, row.outcome)
    clusters = [sums[name] for name in sorted(sums)]
    rng = _rng(seed)
    draws = []
    for _ in range(iterations):
        n = bot = base = 0.0
        for _ in clusters:
            count, b, bb = clusters[int(rng.random() * len(clusters))]
            n, bot, base = n + count, bot + b, base + bb
        draws.append(bot / n - base / n)
    draws.sort()
    tail = (1 - level) / 2
    return _percentile(draws, tail), _percentile(draws, 1 - tail)


def compare(
    rows: list[Scored],
    baseline: str,
    *,
    minimum: int = config.MIN_RESOLVED_TO_SCORE,
    iterations: int = config.BOOTSTRAP_ITERATIONS,
    seed: str = config.BOOTSTRAP_SEED,
    level: float = config.BOOTSTRAP_LEVEL,
) -> Comparison:
    questions = len({row.cluster for row in rows})
    if questions < minimum:
        return Comparison(
            baseline=baseline,
            resolved_questions=questions,
            resolved_forecasts=len(rows),
            verdict=f"{TOO_FEW}: {questions} resolved, {minimum} needed before a score means anything",
        )
    bot = sum(brier(r.p, r.outcome) for r in rows) / len(rows)
    base = sum(brier(r.baseline_p, r.outcome) for r in rows) / len(rows)
    lower, upper = paired_bootstrap(rows, iterations=iterations, seed=seed, level=level)
    if upper < 0:
        verdict = f"better than {baseline}: the whole {level:.0%} interval is below zero"
    elif lower > 0:
        verdict = f"worse than {baseline}: the whole {level:.0%} interval is above zero"
    else:
        verdict = f"not distinguishable from {baseline}: the {level:.0%} interval includes zero"
    return Comparison(
        baseline=baseline,
        resolved_questions=questions,
        resolved_forecasts=len(rows),
        verdict=verdict,
        brier=bot,
        baseline_brier=base,
        difference=bot - base,
        lower=lower,
        upper=upper,
        level=level,
        iterations=iterations,
        seed=seed,
    )


def load_resolutions(path: str | Path) -> dict[Key, int]:
    """One JSON object per line: platform, question_id, resolution_date (or null), outcome (0 or 1), source_url."""
    outcomes: dict[Key, int] = {}
    file = Path(path)
    if not file.exists():
        return outcomes
    for number, line in enumerate(file.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        record = json.loads(line)
        outcome = record.get("outcome")
        if outcome not in (0, 1) or isinstance(outcome, bool):
            raise ValueError(f"resolutions line {number}: outcome must be 0 or 1")
        if not record.get("source_url"):
            raise ValueError(f"resolutions line {number}: an outcome needs the public page it was read from")
        key: Key = (record["platform"], str(record["question_id"]), record.get("resolution_date"))
        if key in outcomes and outcomes[key] != outcome:
            raise ValueError(f"resolutions line {number}: {key} already has a different outcome")
        outcomes[key] = outcome
    return outcomes


def score_ledger(
    ledger: Ledger, outcomes: dict[Key, int], *, include_dry_run: bool = False, minimum: int | None = None
) -> dict[str, Any]:
    """Posted forecasts only, unless include_dry_run, which scores the latest dry-run forecast per key as practice."""
    if include_dry_run:
        latest: dict[Key, dict[str, Any]] = {}
        for record in ledger.forecasts():
            latest[(record["platform"], record["question_id"], record["resolution_date"])] = record
        forecasts = list(latest.values())
    else:
        forecasts = ledger.posted_forecasts()
    half: list[Scored] = []
    fb_market: list[Scored] = []
    fb_dataset: list[Scored] = []
    community: list[Scored] = []
    freeze: list[Scored] = []
    for record in forecasts:
        key: Key = (record["platform"], record["question_id"], record["resolution_date"])
        if key not in outcomes:
            continue
        cluster = f"{record['platform']}:{record['question_id']}"
        against_half = Scored(cluster, record["probability"], 0.5, outcomes[key])
        half.append(against_half)
        is_forecastbench = record["platform"] == FORECASTBENCH
        if is_forecastbench:
            (fb_market if record["resolution_date"] is None else fb_dataset).append(against_half)
        if record.get("community_prediction") is not None:
            row = Scored(cluster, record["probability"], record["community_prediction"], outcomes[key])
            (freeze if is_forecastbench else community).append(row)
    floor = config.MIN_RESOLVED_TO_SCORE if minimum is None else minimum
    comparisons = [compare(half, ALWAYS_HALF, minimum=floor), compare(community, COMMUNITY, minimum=floor)]
    if any(record["platform"] == FORECASTBENCH for record in forecasts):
        comparisons += [
            compare(fb_market, f"{ALWAYS_HALF}, ForecastBench market questions", minimum=floor),
            compare(fb_dataset, f"{ALWAYS_HALF}, ForecastBench dataset questions", minimum=floor),
            compare(freeze, FREEZE_VALUE, minimum=floor),
        ]
    return {
        "scope": "practice: dry-run forecasts included" if include_dry_run else "posted forecasts only",
        "forecasts_in_scope": len(forecasts),
        "unresolved": len(forecasts) - len(half),
        "comparisons": comparisons,
    }


def render(result: dict[str, Any]) -> str:
    lines = [f"Scope: {result['scope']}. {result['forecasts_in_scope']} forecasts, {result['unresolved']} unresolved."]
    for c in result["comparisons"]:
        if c.brier is None:
            lines.append(f"Against {c.baseline}: {c.verdict}.")
            continue
        lines.append(
            f"Against {c.baseline}: Brier {c.brier:.4f} against {c.baseline_brier:.4f} on {c.resolved_questions} "
            f"questions ({c.resolved_forecasts} forecasts). Difference {c.difference:+.4f}, {c.level:.0%} interval "
            f"{c.lower:+.4f} to {c.upper:+.4f} ({c.iterations} seeded draws). {c.verdict[0].upper()}{c.verdict[1:]}."
        )
    if any(c.baseline == FREEZE_VALUE for c in result["comparisons"]):
        lines.append(FREEZE_NOTE)
    return "\n".join(lines)

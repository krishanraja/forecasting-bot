"""Is a method worth trusting yet? Forecast questions the crowd has already forecast, and measure the gap.

Nothing here posts, and nothing here writes the real ledger. The same questions are forecast twice, once with
plain research (the question's own words) and once with planned research, so a gain is a gain over something.

Being near the crowd is not foresight: it shows the bot is not wildly wrong. Being far from it on many questions
at once is good evidence that it is. The bars below were written before the first run and are not to be moved
after one.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

MIN_VOLUME_USD = 10_000  # traded on a question, or its price is a few people's guess
RESOLVES_AFTER_DAYS = 14
SEED = "compare-v1"
DEFAULT_QUESTION_SET = "2026-12-20-llm.json"
RESOLVES_WITHIN_DAYS = 365
MIN_QUESTIONS = 20
MAX_MEAN_GAP = 0.08
FAR = 0.25
MAX_SHARE_FAR = 0.10


@dataclass(frozen=True)
class Row:
    question_id: str
    url: str
    text: str
    crowd: float
    plain: float | None
    planned: float | None


def gap(value: float, crowd: float) -> float:
    return abs(value - crowd)


def verdict(rows: Sequence[Row]) -> tuple[str, list[str]]:
    """The one-word result and the lines that explain it. Only questions both ways answered are counted."""
    both = [r for r in rows if r.plain is not None and r.planned is not None]
    if len(both) < MIN_QUESTIONS:
        return "TOO FEW", [f"Forecast both ways: {len(both)} questions. At least {MIN_QUESTIONS} are needed."]
    planned = [gap(r.planned, r.crowd) for r in both]
    plain = [gap(r.plain, r.crowd) for r in both]
    mean_planned, mean_plain = sum(planned) / len(both), sum(plain) / len(both)
    mean_half = sum(gap(0.5, r.crowd) for r in both) / len(both)
    far = sum(1 for value in planned if value > FAR)
    nearer = sum(1 for new, old in zip(planned, plain, strict=True) if new < old - 1e-9)
    further = sum(1 for new, old in zip(planned, plain, strict=True) if new > old + 1e-9)
    lines = [
        f"Questions forecast both ways: {len(both)} of {len(rows)}.",
        f"Average gap from the crowd: planned research {mean_planned:.1%}, plain research {mean_plain:.1%}, "
        f"always saying 50% {mean_half:.1%}.",
        f"Planned research was nearer on {nearer}, further on {further}, the same on {len(both) - nearer - further}.",
        f"More than {FAR:.0%} away with planned research: {far} of {len(both)}.",
        f"The bar, set before the first run: an average gap of {MAX_MEAN_GAP:.0%} or less, no more than "
        f"{MAX_SHARE_FAR:.0%} of questions over {FAR:.0%} away, and no worse than plain research.",
    ]
    passed = mean_planned <= MAX_MEAN_GAP and far <= MAX_SHARE_FAR * len(both) and mean_planned <= mean_plain
    return ("PASSED" if passed else "NOT PASSED"), lines


def table(rows: Sequence[Row]) -> str:
    """Every question, the largest planned gap first, so the worst answers are the first ones read."""

    def shown(value: float | None) -> str:
        return "none" if value is None else f"{value:.0%}"

    def worst_first(row: Row) -> float:
        return -1.0 if row.planned is None else gap(row.planned, row.crowd)

    lines = ["| Question | Crowd | Planned | Plain |", "|---|---|---|---|"]
    for row in sorted(rows, key=worst_first, reverse=True):
        text = " ".join(row.text.split()).replace("|", "/")
        lines.append(
            f"| [{text}]({row.url}) ({row.question_id}) | {shown(row.crowd)} | {shown(row.planned)} | "
            f"{shown(row.plain)} |"
        )
    return "\n".join(lines)

"""The guardrails. Each one raises rather than warns, and each has a test that can fail."""

from __future__ import annotations

import math
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from . import config


class GuardrailError(Exception):
    """A guardrail refused. The run stops or the question is dropped; nothing is posted."""


class NoSourcesError(GuardrailError):
    pass


class BudgetExceededError(GuardrailError):
    pass


class SubmissionRefusedError(GuardrailError):
    pass


class CoverageError(GuardrailError):
    pass


def clip_probability(p: float) -> float:
    """Clip to the stated band. A value that is not a number between 0 and 1 is refused, never repaired."""
    if isinstance(p, bool) or not isinstance(p, (int, float)) or math.isnan(p) or not 0.0 <= p <= 1.0:
        raise GuardrailError(f"not a probability between 0 and 1: {p!r}")
    return min(config.PROBABILITY_MAX, max(config.PROBABILITY_MIN, float(p)))


def require_sources(sources: Sequence[object], question_id: str) -> None:
    if len(sources) < 1:
        raise NoSourcesError(f"no research source for question {question_id}; no forecast is made without one")


@dataclass
class RunBudget:
    """Caps for one run: how many questions, and how much money. Checked before the work, not after."""

    max_questions: int = config.DEFAULT_MAX_QUESTIONS
    max_cost_usd: float = config.DEFAULT_MAX_COST_USD
    questions_started: int = 0
    cost_usd: float = 0.0
    model_calls: int = 0
    closed_reason: str | None = None  # set when the model route says its own cap is reached
    # One model call at a time. Research runs on threads, and the route refuses more than 60 requests a minute.
    call_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def __post_init__(self) -> None:
        if not 1 <= self.max_questions <= config.HARD_MAX_QUESTIONS:
            raise GuardrailError(f"max_questions must be 1 to {config.HARD_MAX_QUESTIONS}: {self.max_questions}")
        if not 0 < self.max_cost_usd <= config.HARD_MAX_COST_USD:
            raise GuardrailError(f"max_cost_usd must be above 0 and at most {config.HARD_MAX_COST_USD}")

    def start_question(self) -> None:
        with self._lock:
            if self.questions_started >= self.max_questions:
                raise BudgetExceededError(f"question cap reached: {self.max_questions} this run")
            self.questions_started += 1

    def reserve_call(self, estimate_usd: float = config.ASSUMED_COST_PER_CALL_USD) -> None:
        """Called before a model call. Refuses when the estimate would pass the cap."""
        with self._lock:
            if self.closed_reason is not None:
                raise BudgetExceededError(f"no further model call this run: {self.closed_reason}")
            if self.cost_usd + estimate_usd > self.max_cost_usd + 1e-12:
                raise BudgetExceededError(
                    f"cost cap reached: {self.cost_usd:.4f} spent, {estimate_usd:.4f} more would pass "
                    f"{self.max_cost_usd:.2f} USD"
                )

    def close(self, reason: str) -> None:
        """The model route refused on its own cap. Every later call in this run is refused here, uncalled."""
        with self._lock:
            self.closed_reason = reason

    def record_call(self, cost_usd: float | None) -> float:
        """Called after a model call. An unreported cost is counted at the assumed price, never as zero."""
        cost = config.ASSUMED_COST_PER_CALL_USD if cost_usd is None else float(cost_usd)
        if cost < 0:
            raise GuardrailError(f"negative cost reported: {cost}")
        with self._lock:
            self.cost_usd += cost
            self.model_calls += 1
        return cost


def submission_allowed(*, dry_run: bool, env: Mapping[str, str], model_is_fixture: bool) -> bool:
    """True only when dry_run is false AND the repository variable holds the agreed value AND the model is real."""
    if dry_run:
        return False
    if env.get(config.VAR_ALLOW_SUBMISSION, "").strip() != config.ALLOW_SUBMISSION_VALUE:
        raise SubmissionRefusedError(
            f"dry_run is false but the repository variable {config.VAR_ALLOW_SUBMISSION} is not "
            f"'{config.ALLOW_SUBMISSION_VALUE}'. Only Krish sets it. Nothing was submitted."
        )
    if model_is_fixture:
        raise SubmissionRefusedError("a fixture model's forecasts are never submitted. Nothing was submitted.")
    return True


def require_coverage(covered: int, requested: int, label: str) -> float:
    """ForecastBench: refuse a set that covers less than the required share of a question type."""
    if requested <= 0:
        raise CoverageError(f"no {label} forecasts were requested; the question set looks wrong")
    share = covered / requested
    if share < config.FORECASTBENCH_MIN_COVERAGE:
        raise CoverageError(
            f"{label} coverage is {share:.1%} ({covered} of {requested}), under the required "
            f"{config.FORECASTBENCH_MIN_COVERAGE:.0%}. The set is not built for submission."
        )
    return share

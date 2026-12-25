import math

import pytest

from forecast_bot import config
from forecast_bot.guardrails import (
    BudgetExceededError,
    CoverageError,
    GuardrailError,
    NoSourcesError,
    RunBudget,
    SubmissionRefusedError,
    clip_probability,
    require_coverage,
    require_sources,
    submission_allowed,
)


def test_the_band_is_the_stated_one():
    assert (config.PROBABILITY_MIN, config.PROBABILITY_MAX) == (0.02, 0.98)


@pytest.mark.parametrize(("given", "expected"), [(0.0, 0.02), (0.001, 0.02), (1.0, 0.98), (0.999, 0.98), (0.5, 0.5)])
def test_probabilities_are_clipped_to_the_band(given, expected):
    assert clip_probability(given) == expected


@pytest.mark.parametrize("bad", [-0.1, 1.1, math.nan, "0.5", None, True])
def test_a_value_that_is_not_a_probability_is_refused_not_repaired(bad):
    with pytest.raises(GuardrailError):
        clip_probability(bad)


def test_no_source_no_forecast():
    with pytest.raises(NoSourcesError):
        require_sources([], "q1")
    require_sources(["one"], "q1")


def test_the_question_cap_stops_the_next_question():
    budget = RunBudget(max_questions=2, max_cost_usd=1.0)
    budget.start_question()
    budget.start_question()
    with pytest.raises(BudgetExceededError):
        budget.start_question()


def test_the_cost_cap_refuses_before_the_call_that_would_pass_it():
    budget = RunBudget(max_questions=5, max_cost_usd=0.025)
    budget.reserve_call()
    budget.record_call(0.01)
    budget.reserve_call()
    budget.record_call(0.01)
    with pytest.raises(BudgetExceededError):
        budget.reserve_call()
    assert budget.model_calls == 2


def test_an_unreported_cost_is_counted_at_the_assumed_price_never_zero():
    budget = RunBudget()
    assert budget.record_call(None) == config.ASSUMED_COST_PER_CALL_USD
    assert budget.cost_usd == config.ASSUMED_COST_PER_CALL_USD


@pytest.mark.parametrize(("questions", "cost"), [(0, 1.0), (config.HARD_MAX_QUESTIONS + 1, 1.0), (5, 0.0), (5, 5.01)])
def test_caps_cannot_be_set_past_the_hard_ceilings(questions, cost):
    with pytest.raises(GuardrailError):
        RunBudget(max_questions=questions, max_cost_usd=cost)


def test_a_dry_run_never_submits_even_with_the_variable_set():
    assert submission_allowed(dry_run=True, env={config.VAR_ALLOW_SUBMISSION: "yes"}, model_is_fixture=False) is False


@pytest.mark.parametrize("env", [{}, {config.VAR_ALLOW_SUBMISSION: ""}, {config.VAR_ALLOW_SUBMISSION: "true"}])
def test_dry_run_false_alone_does_not_submit(env):
    with pytest.raises(SubmissionRefusedError):
        submission_allowed(dry_run=False, env=env, model_is_fixture=False)


def test_a_fixture_model_is_never_submitted():
    with pytest.raises(SubmissionRefusedError):
        submission_allowed(dry_run=False, env={config.VAR_ALLOW_SUBMISSION: "yes"}, model_is_fixture=True)


def test_submission_needs_both_switches_and_a_real_model():
    assert submission_allowed(dry_run=False, env={config.VAR_ALLOW_SUBMISSION: "yes"}, model_is_fixture=False) is True


def test_coverage_under_the_required_share_is_refused():
    assert require_coverage(19, 20, "market question") == 0.95
    with pytest.raises(CoverageError):
        require_coverage(18, 20, "market question")
    with pytest.raises(CoverageError):
        require_coverage(0, 0, "dataset question")

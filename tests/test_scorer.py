import json
from datetime import date

import pytest

from forecast_bot import config
from forecast_bot.ledger import ForecastEntry, Ledger
from forecast_bot.scorer import (
    CORRELATION_NOTE,
    TOO_FEW,
    WITHHELD,
    Scored,
    brier,
    compare,
    load_resolutions,
    paired_bootstrap,
    render,
    score_ledger,
)

SOURCE = {"url": "https://en.wikipedia.org/wiki/Example", "title": "Example", "retrieved_at": "2026-12-25T00:00:00Z"}


def test_brier_by_hand():
    assert brier(0.8, 1) == pytest.approx(0.04)
    assert brier(0.8, 0) == pytest.approx(0.64)
    assert brier(0.5, 1) == 0.25
    with pytest.raises(ValueError):
        brier(0.5, 2)


def rows(n, p, baseline_p=0.5):
    return [Scored(f"m:{i}", p if i % 2 else 1 - p, baseline_p, i % 2) for i in range(n)]


def test_under_the_minimum_it_says_too_few_and_gives_no_number():
    result = compare(rows(config.MIN_RESOLVED_TO_SCORE - 1, 0.9), "always 0.5")
    assert result.verdict.startswith(TOO_FEW)
    assert result.brier is None and result.lower is None and result.difference is None


def test_the_minimum_counts_questions_not_forecasts():
    five_dates_of_ten_questions = [Scored(f"fb:{i % 10}", 0.9, 0.5, 1) for i in range(50)]
    assert compare(five_dates_of_ten_questions, "always 0.5").verdict.startswith(TOO_FEW)


def test_a_good_forecaster_beats_always_half_with_the_interval_below_zero():
    result = compare(rows(40, 0.9), "always 0.5")
    assert result.brier == pytest.approx(0.01)
    assert result.baseline_brier == pytest.approx(0.25)
    assert result.difference == pytest.approx(-0.24)
    assert result.upper < 0
    assert result.verdict.startswith("better")


def test_a_bad_forecaster_is_called_worse():
    assert compare(rows(40, 0.1), "always 0.5").verdict.startswith("worse")


def test_a_coin_flip_forecaster_is_not_called_better():
    mixed = [Scored(f"m:{i}", 0.7 if i % 4 < 2 else 0.3, 0.5, i % 2) for i in range(40)]
    assert compare(mixed, "always 0.5").verdict.startswith("not distinguishable")


def test_the_same_seed_gives_the_same_interval_and_another_seed_does_not():
    data = [Scored(f"m:{i}", 0.5 + (i % 7) / 20, 0.5, i % 2) for i in range(40)]
    a = paired_bootstrap(data, iterations=500, seed="s1", level=0.9)
    assert a == paired_bootstrap(data, iterations=500, seed="s1", level=0.9)
    assert a != paired_bootstrap(data, iterations=500, seed="s2", level=0.9)


def test_the_bootstrap_is_pinned_to_known_numbers():
    data = [Scored(f"m:{i}", 0.5 + (i % 7) / 20, 0.5, i % 2) for i in range(40)]
    lower, upper = paired_bootstrap(data, iterations=500, seed="pinned", level=0.9)
    assert (round(lower, 6), round(upper, 6)) == PINNED
    point = sum(brier(r.p, r.outcome) - brier(r.baseline_p, r.outcome) for r in data) / len(data)
    assert lower < point < upper


# Read from the first run and frozen. A change to the resampling, the seed rule or the percentile breaks this.
PINNED = (-0.016381, 0.072806)


def _ledger(tmp_path, n, posted=True, dry_run=False):
    ledger = Ledger(tmp_path / "l.jsonl")
    for i in range(n):
        record = ledger.append_forecast(
            ForecastEntry(
                platform="metaculus",
                question_id=str(i),
                question_text_sha256="h",
                probability=0.9 if i % 2 else 0.1,
                model="m",
                sources=[SOURCE],
                created_at="2026-12-25T00:00:00Z",
                method_version=config.METHOD_VERSION,
                dry_run=dry_run,
                run_id="r",
                community_prediction=0.6 if i < 5 else None,
            )
        )
        if posted:
            ledger.append_posted(record["entry_id"], posted_at="2026-12-25T00:00:01Z", via="test")
    return ledger


def test_only_posted_forecasts_are_scored(tmp_path):
    ledger = _ledger(tmp_path, 40, posted=False)
    outcomes = {("metaculus", str(i), None): i % 2 for i in range(40)}
    result = score_ledger(ledger, outcomes)
    assert result["forecasts_in_scope"] == 0
    assert "too few resolved questions" in render(result)


def test_scoring_the_ledger_end_to_end(tmp_path):
    ledger = _ledger(tmp_path, 40)
    outcomes = {("metaculus", str(i), None): i % 2 for i in range(36)}
    result = score_ledger(ledger, outcomes)
    half, community = result["comparisons"]
    assert result["unresolved"] == 4
    assert half.resolved_questions == 36 and half.brier == pytest.approx(0.01)
    assert community.resolved_questions == 5 and community.verdict.startswith(TOO_FEW)
    text = render(result)
    assert "Against always 0.5: Brier 0.0100 against 0.2500 on 36 questions" in text
    assert "No outcome: 4 of 40 forecasts had no outcome" in text
    assert "4 more carry no date" in text and result["withheld"] is False
    assert CORRELATION_NOTE in text and "too narrow" in CORRELATION_NOTE
    assert "Against community prediction: too few resolved questions: 5 resolved, 30 needed" in text


def test_dry_run_forecasts_are_scored_only_as_practice(tmp_path):
    ledger = _ledger(tmp_path, 40, posted=False, dry_run=True)
    outcomes = {("metaculus", str(i), None): i % 2 for i in range(40)}
    assert score_ledger(ledger, outcomes, include_dry_run=True)["scope"].startswith("practice")


def test_an_outcome_needs_its_public_source(tmp_path):
    path = tmp_path / "r.jsonl"
    path.write_text(json.dumps({"platform": "metaculus", "question_id": "1", "outcome": 1}) + "\n")
    with pytest.raises(ValueError, match="public page"):
        load_resolutions(path)
    path.write_text(json.dumps({"platform": "metaculus", "question_id": "1", "outcome": 0.5, "source_url": "u"}) + "\n")
    with pytest.raises(ValueError, match="0 or 1"):
        load_resolutions(path)
    path.write_text(json.dumps({"platform": "metaculus", "question_id": 1, "outcome": 1, "source_url": "u"}) + "\n")
    assert load_resolutions(path) == {("metaculus", "1", None): 1}


def _forecastbench_ledger(tmp_path, n):
    ledger = Ledger(tmp_path / "fb.jsonl")
    for i in range(n):
        market = i % 4 == 0
        record = ledger.append_forecast(
            ForecastEntry(
                platform="forecastbench",
                question_id=f"src:{i}",
                resolution_date=None if market else "2027-01-20",
                question_text_sha256="h",
                probability=0.8,
                model="m",
                sources=[SOURCE],
                created_at="2026-12-25T00:00:00Z",
                method_version=config.METHOD_VERSION,
                dry_run=False,
                run_id="r",
                community_prediction=0.8 if market else None,
            )
        )
        ledger.append_posted(record["entry_id"], posted_at="2026-12-25T00:00:01Z", via="test")
    return ledger


def test_forecastbench_market_and_dataset_questions_are_scored_apart_and_the_freeze_value_is_named(tmp_path):
    ledger = _forecastbench_ledger(tmp_path, 160)
    outcomes = {("forecastbench", f"src:{i}", None if i % 4 == 0 else "2027-01-20"): 1 for i in range(160)}
    result = score_ledger(ledger, outcomes)
    by_name = {c.baseline: c for c in result["comparisons"]}
    assert by_name["always 0.5"].resolved_questions == 160
    assert by_name["always 0.5, ForecastBench market questions"].resolved_questions == 40
    assert by_name["always 0.5, ForecastBench dataset questions"].resolved_questions == 120
    assert by_name["community prediction"].resolved_questions == 0, "a freeze value is not a community prediction"
    freeze = next(c for name, c in by_name.items() if name.startswith("market value at freeze"))
    assert "10 days before the due date" in freeze.baseline
    # The bot repeated the freeze value: it beats always 0.5 on market questions and is no better than the market.
    assert by_name["always 0.5, ForecastBench market questions"].verdict.startswith("better than")
    assert freeze.difference == 0 and freeze.verdict.startswith("not distinguishable")
    text = render(result)
    assert "shows no foresight" in text and "at forecast time" not in text


def test_a_metaculus_only_ledger_is_not_given_forecastbench_lines(tmp_path):
    ledger = _ledger(tmp_path, 4)
    result = score_ledger(ledger, {})
    assert [c.baseline for c in result["comparisons"]] == ["always 0.5", "community prediction"]
    assert "freeze" not in render(result)


def _dated_ledger(tmp_path, n, resolves_by="2027-01-31"):
    ledger = Ledger(tmp_path / "dated.jsonl")
    for i in range(n):
        record = ledger.append_forecast(
            ForecastEntry(
                platform="metaculus",
                question_id=str(i),
                question_text_sha256="h",
                probability=0.9 if i % 2 else 0.1,
                model="m",
                sources=[SOURCE],
                created_at="2026-12-25T00:00:00Z",
                method_version=config.METHOD_VERSION,
                dry_run=False,
                run_id="r",
                resolves_by=resolves_by,
            )
        )
        ledger.append_posted(record["entry_id"], posted_at="2026-12-25T00:00:01Z", via="test")
    return ledger


AFTER, BEFORE = date(2027, 2, 1), date(2027, 1, 30)


def test_the_share_of_due_forecasts_that_may_lack_an_outcome_is_stated_and_is_ten_percent():
    assert config.MAX_DUE_WITHOUT_OUTCOME == 0.10


def test_forecasts_with_no_outcome_are_counted_in_the_report_not_dropped_in_silence(tmp_path):
    ledger = _dated_ledger(tmp_path, 40)
    result = score_ledger(ledger, {("metaculus", str(i), None): i % 2 for i in range(36)}, today=AFTER)
    assert (result["unresolved"], result["due"], result["due_without_outcome"]) == (4, 40, 4)
    text = render(result)
    assert "No outcome: 4 of 40 forecasts had no outcome" in text
    assert "Of the 40 that are due" in text and ", 4 have none." in text
    assert result["withheld"] is False, "4 of 40 is 10%, which is the most allowed"
    assert "Brier 0.0100" in text


def test_no_skill_figure_is_printed_when_too_many_due_forecasts_lack_an_outcome(tmp_path):
    ledger = _dated_ledger(tmp_path, 40)
    result = score_ledger(ledger, {("metaculus", str(i), None): i % 2 for i in range(35)}, today=AFTER)
    assert result["withheld"] is True and result["due_without_outcome"] == 5, "5 of 40 is 12.5%"
    assert all(c.brier is None and c.lower is None and c.difference is None for c in result["comparisons"])
    assert all(c.verdict.startswith(WITHHELD) for c in result["comparisons"])
    text = render(result)
    assert "No skill figure is given: 12% of the due forecasts have no outcome" in text
    assert "more than 10% is too many" in text
    assert "Brier" not in text and "interval" not in text and "better than" not in text


def test_a_forecast_whose_date_has_not_come_is_not_counted_as_missing(tmp_path):
    ledger = _dated_ledger(tmp_path, 40)
    result = score_ledger(ledger, {("metaculus", str(i), None): i % 2 for i in range(30)}, today=BEFORE)
    assert (result["due"], result["due_without_outcome"], result["withheld"]) == (30, 0, False)
    assert "No outcome: 10 of 40 forecasts had no outcome" in render(result)


def test_a_forecastbench_resolution_date_is_the_date_a_dataset_forecast_is_due(tmp_path):
    ledger = _forecastbench_ledger(tmp_path, 160)  # dataset questions are for 2027-01-20; market ones carry no date
    outcomes = {("forecastbench", f"src:{i}", "2027-01-20"): 1 for i in range(160) if i % 4 and i < 120}
    late = score_ledger(ledger, outcomes, today=date(2027, 1, 21))
    assert (late["due"], late["due_without_outcome"], late["undated_without_outcome"]) == (120, 30, 40)
    assert late["withheld"] is True
    early = score_ledger(ledger, outcomes, today=date(2027, 1, 19))
    assert (early["due"], early["due_without_outcome"], early["withheld"]) == (90, 0, False)

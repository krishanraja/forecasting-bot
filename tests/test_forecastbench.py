import copy
import re
from datetime import date

import pytest

from forecast_bot import forecastbench as fb
from forecast_bot.guardrails import CoverageError, RunBudget
from forecast_bot.ledger import Ledger
from forecast_bot.model_client import FixtureModelClient, ModelCapReachedError, ModelReply
from forecast_bot.research import FixtureResearch, Source

SOURCE = Source("https://en.wikipedia.org/wiki/Example", "Example", "2026-12-25T00:00:00Z")
_DATES = re.compile(r"^(\d{4}-\d{2}-\d{2}): NN%$", re.MULTILINE)


def reply(prompt: str) -> str:
    dates = _DATES.findall(prompt)
    return "\n".join(f"{d}: 60%" for d in dates) if dates else "Probability: 35%"


def forecast(question_set, tmp_path, model=None, sources=(SOURCE,), budget=None, dry_run=True):
    ledger = Ledger(tmp_path / "ledger.jsonl")
    forecasts, problems = fb.forecast_question_set(
        question_set,
        model=model or FixtureModelClient(reply),
        researcher=FixtureResearch(list(sources)),
        ledger=ledger,
        budget=budget or RunBudget(max_questions=600, max_cost_usd=1.0),
        dry_run=dry_run,
        run_id="test",
        today=date(2026, 12, 20),
        clock=lambda: "2026-12-20T01:00:00Z",
    )
    return forecasts, problems, ledger


def build(question_set, forecasts, **kw):
    options = dict(organization="Test Org", model="test model", model_organization="Test Org", number=1)
    return fb.build_forecast_set(question_set, forecasts, **{**options, **kw})


def test_the_real_question_set_shape_is_read(question_set_payload):
    qs = fb.parse_question_set(question_set_payload)
    assert (qs.forecast_due_date, qs.name) == ("2026-12-20", "2026-12-20-llm.json")
    assert len(qs.market()) == 20 and len(qs.dataset()) == 20
    assert {q.source for q in qs.market()} == {"kalshi", "metaculus", "polymarket"}
    assert sorted(len(q.resolution_dates) for q in qs.dataset()) == [4] + [5] * 19
    assert all(q.requested() == [None] for q in qs.market())


def test_the_platforms_own_number_is_kept_only_where_it_is_a_probability(question_set_payload):
    qs = fb.parse_question_set(question_set_payload)
    assert all(0 <= q.community_prediction() <= 1 for q in qs.market())
    assert all(q.community_prediction() is None for q in qs.dataset())


@pytest.mark.parametrize(
    "damage",
    [
        lambda p: p.pop("forecast_due_date"),
        lambda p: p.update(question_set="latest-llm.json"),
        lambda p: p.update(questions=[]),
        lambda p: p["questions"][0].pop("resolution_dates"),
        lambda p: p["questions"][0].update(id=["a", "b"]),
        lambda p: p["questions"][0].update(resolution_dates="soon"),
        lambda p: p["questions"].append(copy.deepcopy(p["questions"][0])),
    ],
)
def test_a_question_set_that_is_not_in_the_format_is_refused(question_set_payload, damage):
    damage(question_set_payload)
    with pytest.raises(fb.FormatError):
        fb.parse_question_set(question_set_payload)


def test_a_symlink_file_that_holds_only_a_name_is_explained(tmp_path):
    path = tmp_path / "latest-llm.json"
    path.write_text("2026-12-20-llm.json")
    with pytest.raises(fb.FormatError, match="download that file"):
        fb.load_question_set(path)


def test_dataset_templates_are_filled_in(question_set_payload):
    qs = fb.parse_question_set(question_set_payload)
    question = next(q for q in qs.dataset() if "{resolution_date}" in q.text)
    text = fb.render_question(question, qs.forecast_due_date, question.resolution_dates[0])
    assert "{" not in text and qs.forecast_due_date in text


def test_a_full_set_is_built_validated_and_named(question_set_payload, tmp_path):
    qs = fb.parse_question_set(question_set_payload)
    forecasts, problems, ledger = forecast(qs, tmp_path)
    assert problems == []
    assert len(forecasts) == 20 + 19 * 5 + 4
    name, forecast_set = build(qs, forecasts)
    assert name == "2026-12-20.test-org.1.json"
    assert set(forecast_set) == {"organization", "model", "model_organization", "question_set", "forecasts"}
    assert forecast_set["question_set"] == "2026-12-20-llm.json"
    market = next(f for f in forecast_set["forecasts"] if f["resolution_date"] is None)
    assert set(market) == {"id", "source", "forecast", "resolution_date", "reasoning"} and market["forecast"] == 0.35
    fb.validate_forecast_set(forecast_set, qs)
    assert fb.coverage(qs, forecasts) == {"market": (20, 20), "dataset": (20, 20)}


def test_every_forecast_is_in_the_ledger_and_flagged_as_a_dry_run(question_set_payload, tmp_path):
    qs = fb.parse_question_set(question_set_payload)
    forecasts, _, ledger = forecast(qs, tmp_path)
    records = list(ledger.records())
    assert len(records) == len(forecasts) and all(r["dry_run"] and r["platform"] == "forecastbench" for r in records)
    assert {(r["question_id"], r["resolution_date"]) for r in records} == {
        (f"{f['source']}:{f['id']}", f["resolution_date"]) for f in forecasts
    }
    assert ledger.verify() == len(forecasts)


def drop(forecasts, qs, kind, how_many):
    targets = {(q.source, q.id) for q in (qs.market() if kind == "market" else qs.dataset())[:how_many]}
    return [f for f in forecasts if (f["source"], f["id"]) not in targets]


@pytest.mark.parametrize("kind", ["market", "dataset"])
def test_ninety_five_percent_coverage_builds_and_ninety_percent_is_refused(question_set_payload, tmp_path, kind):
    qs = fb.parse_question_set(question_set_payload)
    forecasts, _, _ = forecast(qs, tmp_path)
    build(qs, drop(forecasts, qs, kind, 1))  # 19 of 20
    with pytest.raises(CoverageError, match=f"{kind} question coverage is 90.0%"):
        build(qs, drop(forecasts, qs, kind, 2))  # 18 of 20


def test_a_dataset_question_missing_one_date_does_not_count_as_covered(question_set_payload, tmp_path):
    qs = fb.parse_question_set(question_set_payload)
    forecasts, _, _ = forecast(qs, tmp_path)
    two = qs.dataset()[:2]
    partial = [
        f
        for f in forecasts
        if not any((f["source"], f["id"], f["resolution_date"]) == (q.source, q.id, q.resolution_dates[0]) for q in two)
    ]
    assert fb.coverage(qs, partial)["dataset"] == (18, 20)
    with pytest.raises(CoverageError):
        build(qs, partial)


def test_questions_with_no_source_are_not_forecast_and_the_set_is_refused(question_set_payload, tmp_path):
    qs = fb.parse_question_set(question_set_payload)
    model = FixtureModelClient(reply)
    forecasts, problems, ledger = forecast(qs, tmp_path, model=model, sources=())
    assert forecasts == [] and len(problems) == 40 and model.prompts == []
    assert list(ledger.records()) == []
    with pytest.raises(CoverageError):
        build(qs, forecasts)


def test_the_question_cap_stops_the_round_and_the_short_set_is_refused(question_set_payload, tmp_path):
    qs = fb.parse_question_set(question_set_payload)
    forecasts, problems, _ = forecast(qs, tmp_path, budget=RunBudget(max_questions=10, max_cost_usd=1.0))
    assert len({(f["source"], f["id"]) for f in forecasts}) == 10
    assert "question cap reached" in problems[-1]
    with pytest.raises(CoverageError):
        build(qs, forecasts)


def test_the_cost_cap_stops_the_round(question_set_payload, tmp_path):
    class Costly(FixtureModelClient):
        def complete(self, prompt):
            r = super().complete(prompt)
            return type(r)(text=r.text, model=r.model, cost_usd=0.01)

    qs = fb.parse_question_set(question_set_payload)
    budget = RunBudget(max_questions=600, max_cost_usd=0.05)
    forecasts, problems, _ = forecast(qs, tmp_path, model=Costly(reply), budget=budget)
    assert budget.model_calls == 5 and "cost cap reached" in problems[-1]


def test_out_of_band_replies_are_clipped_in_the_set_and_the_ledger(question_set_payload, tmp_path):
    def sure(prompt):
        dates = _DATES.findall(prompt)
        return "\n".join(f"{d}: 100%" for d in dates) if dates else "Probability: 0%"

    qs = fb.parse_question_set(question_set_payload)
    forecasts, _, ledger = forecast(qs, tmp_path, model=FixtureModelClient(sure))
    assert {f["forecast"] for f in forecasts} == {0.02, 0.98}
    assert {r["probability"] for r in ledger.records()} == {0.02, 0.98}


@pytest.mark.parametrize(
    ("damage", "message"),
    [
        (lambda s: s.update(extra=1), "exactly the keys"),
        (lambda s: s.update(question_set="2026-12-06-llm.json"), "question_set is"),
        (lambda s: s.update(model=" "), "model must be"),
        (lambda s: s["forecasts"][0].update(forecast=1.2), "not a number in"),
        (lambda s: s["forecasts"][0].update(forecast=0.999), "outside this bot's band"),
        (lambda s: s["forecasts"][0].update(forecast="0.5"), "not a number in"),
        (lambda s: s["forecasts"][0].update(confidence="high"), "unknown keys"),
        (lambda s: s["forecasts"][0].pop("resolution_date"), "missing"),
        (lambda s: s["forecasts"][0].update(id="not-in-the-set"), "does not ask"),
        (lambda s: s["forecasts"].append(dict(s["forecasts"][0])), "repeats"),
        (lambda s: s["forecasts"][0].update(reasoning=5), "reasoning"),
    ],
)
def test_the_validator_rejects_each_departure_from_the_format(question_set_payload, tmp_path, damage, message):
    qs = fb.parse_question_set(question_set_payload)
    forecasts, _, _ = forecast(qs, tmp_path)
    _, forecast_set = build(qs, forecasts)
    damage(forecast_set)
    with pytest.raises(fb.FormatError, match=message):
        fb.validate_forecast_set(forecast_set, qs)


def test_the_validator_accepts_the_shape_the_wiki_shows(question_set_payload):
    # The two example forecasts in the wiki, "How to submit to ForecastBench", sections 5.1 and 5.2, with ids
    # and dates swapped for ones this question set asks.
    qs = fb.parse_question_set(question_set_payload)
    market, dataset = qs.market()[0], qs.dataset()[0]
    wiki_shaped = {
        "organization": "An Org",
        "model": "a model",
        "model_organization": "An Org",
        "question_set": qs.name,
        "forecasts": [
            {"id": market.id, "source": market.source, "forecast": 0.32, "resolution_date": None, "reasoning": None},
            {
                "id": dataset.id,
                "source": dataset.source,
                "forecast": 0.53,
                "resolution_date": dataset.resolution_dates[0],
                "reasoning": None,
            },
        ],
    }
    fb.validate_forecast_set(wiki_shaped, qs)


def test_names_are_krishs_and_are_never_defaulted(question_set_payload, tmp_path):
    qs = fb.parse_question_set(question_set_payload)
    forecasts, _, _ = forecast(qs, tmp_path)
    for missing in ("organization", "model", "model_organization"):
        with pytest.raises(fb.FormatError, match="Krish's to choose"):
            build(qs, forecasts, **{missing: ""})


def test_an_anonymous_set_uses_the_assigned_number_everywhere(question_set_payload, tmp_path):
    qs = fb.parse_question_set(question_set_payload)
    forecasts, _, _ = forecast(qs, tmp_path)
    name, forecast_set = build(qs, forecasts, anonymous_number=7, number=2)
    assert name == "2026-12-20.anonymous-7.2.json"
    assert forecast_set["organization"] == forecast_set["model_organization"] == "Anonymous 7"


def test_a_round_takes_three_sets_and_one_under_the_organisations_name():
    fb.check_round(["2026-12-20.anonymous-7.1.json", "2026-12-20.anonymous-7.2.json"], "2026-12-20.test-org.3.json")
    fb.check_round(["2026-12-06.test-org.1.json"], "2026-12-20.test-org.1.json")
    with pytest.raises(fb.FormatError, match="only one may"):
        fb.check_round(["2026-12-20.test-org.1.json"], "2026-12-20.test-org.2.json")
    with pytest.raises(fb.FormatError, match="at most three"):
        fb.check_round(
            [f"2026-12-20.anonymous-7.{n}.json" for n in (1, 2, 3)],
            "2026-12-20.test-org.4.json",
        )
    with pytest.raises(fb.FormatError, match="number must be 1 to 3"):
        fb.build_forecast_set(None, [], organization="o", model="m", model_organization="o", number=4)


def test_a_capped_route_ends_the_round_instead_of_being_asked_for_every_question(question_set_payload, tmp_path):
    class CappedAfterTwo(FixtureModelClient):
        calls = 0

        def complete(self, prompt):
            type(self).calls += 1
            if type(self).calls > 2:
                raise ModelCapReachedError("the fleet route answered HTTP 429")
            return super().complete(prompt)

    qs = fb.parse_question_set(question_set_payload)
    budget = RunBudget(max_questions=600, max_cost_usd=1.0)
    forecasts, problems, _ = forecast(qs, tmp_path, model=CappedAfterTwo(reply), budget=budget)
    assert CappedAfterTwo.calls == 3, "40 questions, and the route is asked once after its cap answer, not 38 times"
    assert len(problems) == 1 and problems[0].startswith("stopped at ") and "429" in problems[0]
    assert budget.closed_reason
    with pytest.raises(CoverageError):
        build(qs, forecasts)


def test_the_ledger_names_the_model_that_answered(question_set_payload, tmp_path):
    class Rerouted(FixtureModelClient):
        def complete(self, prompt):
            return ModelReply(text=reply(prompt), model="provider/the-one-that-answered", cost_usd=0.0)

    qs = fb.parse_question_set(question_set_payload)
    _, _, ledger = forecast(qs, tmp_path, model=Rerouted(reply, model_name="the-one-asked-for"))
    assert {r["model"] for r in ledger.records()} == {"provider/the-one-that-answered"}


def test_an_anonymous_set_may_not_name_the_organisation_in_its_model_field(question_set_payload, tmp_path):
    qs = fb.parse_question_set(question_set_payload)
    forecasts, _, _ = forecast(qs, tmp_path)
    with pytest.raises(fb.FormatError, match="must not contain the organisation"):
        build(qs, forecasts, anonymous_number=7, organization="Test Org", model="Test Org forecaster v1")
    name, forecast_set = build(qs, forecasts, anonymous_number=7, organization="Test Org", model="plain v1")
    assert name == "2026-12-20.anonymous-7.1.json" and forecast_set["organization"] == "Anonymous 7"


def test_the_freeze_value_is_recorded_for_market_questions_only(question_set_payload, tmp_path):
    qs = fb.parse_question_set(question_set_payload)
    _, _, ledger = forecast(qs, tmp_path)
    for record in ledger.records():
        if record["resolution_date"] is not None:
            assert record["community_prediction"] is None


def test_the_prompt_carries_the_markets_own_criteria_and_its_close_date_where_the_set_gives_them(
    question_set_payload, tmp_path
):
    qs = fb.parse_question_set(question_set_payload)
    model = FixtureModelClient(reply)
    _, _, ledger = forecast(qs, tmp_path, model=model)
    first = qs.questions[0]
    assert first.source == "kalshi" and first.closes == "2026-12-31" and first.market_criteria
    prompt = model.prompts[0]
    assert first.resolution_criteria in prompt
    assert f"The market's own resolution criteria: {first.market_criteria}" in prompt
    assert "The question closes on: 2026-12-31\n" in prompt
    dataset = next(i for i, q in enumerate(qs.questions) if not q.is_market)
    assert qs.questions[dataset].closes is None and qs.questions[dataset].market_criteria == ""
    assert "closes on" not in model.prompts[dataset] and "market's own" not in model.prompts[dataset]
    assert "N/A" not in model.prompts[dataset].split("Public sources")[0].split("How it resolves:")[1]
    by_date = {r["question_id"]: r["resolves_by"] for r in ledger.records() if r["resolution_date"] is None}
    assert by_date[first.ledger_id] == "2026-12-31"
    assert all(r["resolves_by"] is None for r in ledger.records() if r["resolution_date"] is not None)

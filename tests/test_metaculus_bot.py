import asyncio
import json

import pytest
from forecasting_tools import BinaryQuestion, ForecastBot, NumericQuestion

from conftest import FIXTURES
from forecast_bot import config
from forecast_bot.guardrails import GuardrailError, RunBudget
from forecast_bot.ledger import Ledger
from forecast_bot.metaculus_bot import LedgerFirstBot
from forecast_bot.model_client import FixtureModelClient, ModelCapReachedError, ModelReply
from forecast_bot.research import FixtureResearch, Source

SOURCE = Source("https://en.wikipedia.org/wiki/Example", "Example", "2026-12-25T00:00:00Z", "An excerpt.")


class RealishModel(FixtureModelClient):
    """Canned replies, but not flagged as a fixture, standing in for a real route in tests of the submit path."""

    is_fixture = False


class FakeMetaculus:
    """Stands in for forecasting-tools' MetaculusClient. Records what would be posted, and what the ledger held then."""

    def __init__(self, ledger_path, fail=False, fail_comment=False):
        self.predictions, self.comments, self.ledger_at_post, self.ledger_at_comment = [], [], [], []
        self._ledger_path, self._fail, self._fail_comment = ledger_path, fail, fail_comment

    def post_binary_question_prediction(self, question_id, prediction_in_decimal):
        self.ledger_at_post.append(self._ledger_path.read_text() if self._ledger_path.exists() else "")
        if self._fail:
            raise RuntimeError("Metaculus is down")
        self.predictions.append((question_id, prediction_in_decimal))

    def post_question_comment(self, post_id, comment):
        self.ledger_at_comment.append(self._ledger_path.read_text())
        if self._fail_comment:
            raise RuntimeError("the comment endpoint is down")
        self.comments.append((post_id, comment))


def questions():
    return [BinaryQuestion(**q) for q in json.loads((FIXTURES / "metaculus" / "questions.json").read_text("utf-8"))]


def make(tmp_path, *, submit, reply="Reasons.\nProbability: 30%", sources=(SOURCE,), budget=None, model=None, **kw):
    path = tmp_path / "ledger.jsonl"
    fake = FakeMetaculus(path, fail=kw.pop("fail", False), fail_comment=kw.pop("fail_comment", False))
    bot = LedgerFirstBot(
        model=model or (RealishModel(reply) if submit else FixtureModelClient(reply)),
        researcher=FixtureResearch(list(sources)),
        ledger=Ledger(path),
        budget=budget or RunBudget(max_questions=10, max_cost_usd=1.0),
        submit=submit,
        run_id="test-run",
        metaculus_client=fake,
        clock=lambda: "2026-12-25T00:00:00Z",
        **kw,
    )
    return bot, fake, Ledger(path)


def run(bot, qs):
    return asyncio.run(bot.forecast_questions(qs, return_exceptions=True))


def test_it_is_a_forecasting_tools_bot_whose_parent_never_posts(tmp_path):
    bot, _, _ = make(tmp_path, submit=True)
    assert isinstance(bot, ForecastBot)
    assert bot.publish_reports_to_metaculus is False


def test_a_dry_run_writes_the_ledger_and_posts_nothing(tmp_path):
    bot, fake, ledger = make(tmp_path, submit=False)
    reports = run(bot, questions())
    assert [r.prediction for r in reports] == [0.3, 0.3, 0.3]
    assert fake.predictions == [] and fake.comments == []
    records = list(ledger.records())
    assert len(records) == 3 and all(r["kind"] == "forecast" and r["dry_run"] for r in records)
    first = next(r for r in records if r["question_id"] == "800001")
    assert first["community_prediction"] == 0.6
    assert first["sources"] == [SOURCE.for_ledger()]
    assert first["method_version"] == config.METHOD_VERSION and first["model"] == "fixture-model"


def test_a_real_run_writes_the_ledger_before_it_posts(tmp_path):
    bot, fake, ledger = make(tmp_path, submit=True)
    run(bot, questions()[:1])
    assert fake.predictions == [(800001, 0.3)]
    assert len(fake.comments) == 1
    at_post = [json.loads(line) for line in fake.ledger_at_post[0].splitlines()]
    assert [r["kind"] for r in at_post] == ["forecast"], "the forecast line must exist before the post"
    assert at_post[0]["probability"] == 0.3 and at_post[0]["dry_run"] is False
    assert [r["kind"] for r in ledger.records()] == ["forecast", "posted"]
    assert ledger.verify() == 2


def test_a_failed_post_leaves_the_forecast_in_the_ledger_and_no_posted_line(tmp_path):
    bot, fake, ledger = make(tmp_path, submit=True, fail=True)
    reports = run(bot, questions()[:1])
    assert isinstance(reports[0], BaseException)
    assert [r["kind"] for r in ledger.records()] == ["forecast"]


def test_no_source_means_no_forecast_no_ledger_line_and_no_post(tmp_path):
    bot, fake, ledger = make(tmp_path, submit=True, sources=())
    reports = run(bot, questions()[:1])
    assert isinstance(reports[0], BaseException) and "no research source" in str(reports[0])
    assert list(ledger.records()) == [] and fake.predictions == []
    assert bot._model.prompts == [], "the model must not be called without a source"


@pytest.mark.parametrize(("said", "kept"), [("100", 0.98), ("0", 0.02), ("99.9", 0.98), ("55", 0.55)])
def test_what_is_posted_and_recorded_is_inside_the_band(tmp_path, said, kept):
    bot, fake, ledger = make(tmp_path, submit=True, reply=f"Probability: {said}%")
    run(bot, questions()[:1])
    assert fake.predictions == [(800001, kept)]
    assert next(ledger.records())["probability"] == kept


def test_a_reply_with_no_probability_line_is_not_guessed(tmp_path):
    bot, fake, ledger = make(tmp_path, submit=True, reply="I think it is likely.")
    reports = run(bot, questions()[:1])
    assert isinstance(reports[0], BaseException)
    assert list(ledger.records()) == [] and fake.predictions == []


def test_the_question_cap_holds(tmp_path):
    bot, fake, ledger = make(tmp_path, submit=True, budget=RunBudget(max_questions=2, max_cost_usd=1.0))
    reports = run(bot, questions())
    assert len(reports) == 2 and len(fake.predictions) == 2
    assert any("over the cap of 2" in line for line in bot.skipped)


def test_the_cost_cap_stops_model_calls(tmp_path):
    class Costly(RealishModel):
        def complete(self, prompt):
            reply = super().complete(prompt)
            return type(reply)(text=reply.text, model=reply.model, cost_usd=0.05)

    budget = RunBudget(max_questions=10, max_cost_usd=0.06)
    bot, fake, ledger = make(tmp_path, submit=True, budget=budget, model=Costly("Probability: 30%"))
    reports = run(bot, questions())
    assert budget.model_calls == 2 and budget.cost_usd == pytest.approx(0.10)
    assert sum(isinstance(r, BaseException) for r in reports) == 1
    assert len(fake.predictions) == 2


def test_an_unreported_cost_still_counts_against_the_cap(tmp_path):
    class Silent(RealishModel):
        def complete(self, prompt):
            reply = super().complete(prompt)
            return type(reply)(text=reply.text, model=reply.model, cost_usd=None)

    budget = RunBudget(max_questions=10, max_cost_usd=0.015)
    bot, fake, _ = make(tmp_path, submit=True, budget=budget, model=Silent("Probability: 30%"))
    run(bot, questions())
    assert budget.model_calls == 1 and len(fake.predictions) == 1


def test_a_posted_question_is_skipped_on_the_next_run_and_never_reposted(tmp_path):
    bot, fake, ledger = make(tmp_path, submit=True)
    run(bot, questions()[:1])
    again, fake2, _ = make(tmp_path, submit=True, reply="Probability: 90%")
    reports = run(again, questions()[:1])
    assert reports == [] and fake2.predictions == []
    assert any("already posted" in line for line in again.skipped)
    assert [r["probability"] for r in ledger.posted_forecasts()] == [0.3]


def test_a_fixture_model_cannot_be_given_the_submit_switch(tmp_path):
    with pytest.raises(GuardrailError, match="fixture"):
        make(tmp_path, submit=True, model=FixtureModelClient("Probability: 30%"))


def test_other_question_types_are_skipped_not_guessed(tmp_path):
    numeric = NumericQuestion(
        question_text="How many?",
        id_of_question=1,
        id_of_post=2,
        page_url="https://www.metaculus.com/questions/2/",
        upper_bound=10,
        lower_bound=0,
        open_upper_bound=False,
        open_lower_bound=False,
    )
    bot, fake, ledger = make(tmp_path, submit=True)
    assert run(bot, [numeric]) == []
    assert any("not a binary question" in line for line in bot.skipped)


def test_the_median_of_several_predictions_is_what_is_recorded(tmp_path):
    replies = iter(["Probability: 20%", "Probability: 80%", "Probability: 40%"])
    model = RealishModel(lambda prompt: next(replies))
    bot, fake, ledger = make(tmp_path, submit=True, model=model, predictions_per_research_report=3)
    run(bot, questions()[:1])
    assert fake.predictions == [(800001, 0.4)]


def test_the_prompt_carries_the_sources_and_no_key(tmp_path):
    bot, _, _ = make(tmp_path, submit=False)
    run(bot, questions()[:1])
    prompt = bot._model.prompts[0]
    assert SOURCE.url in prompt and "An excerpt." in prompt and "NEPA" in prompt


def test_the_posted_line_is_written_after_the_prediction_and_before_the_comment(tmp_path):
    bot, fake, ledger = make(tmp_path, submit=True)
    run(bot, questions()[:1])
    kinds = [json.loads(line)["kind"] for line in fake.ledger_at_comment[0].splitlines()]
    assert kinds == ["forecast", "posted"], "the posted line must not wait for the comment"


def test_a_forecast_that_posted_is_recorded_even_when_its_comment_fails(tmp_path):
    bot, fake, ledger = make(tmp_path, submit=True, fail_comment=True)
    reports = run(bot, questions()[:1])
    assert fake.predictions == [(800001, 0.3)] and fake.comments == []
    assert not isinstance(reports[0], BaseException), "the forecast is live, so the question did not fail"
    assert [r["kind"] for r in ledger.records()] == ["forecast", "posted"]
    assert len(ledger.posted_forecasts()) == 1, "a live forecast with no posted line would never be scored"
    assert len(bot.warnings) == 1 and "comment failed" in bot.warnings[0]


def test_the_ledger_names_the_model_that_answered_not_the_one_asked_for(tmp_path):
    class Rerouted(RealishModel):
        def complete(self, prompt):
            return ModelReply(text="Probability: 30%", model="provider/the-one-that-answered", cost_usd=0.001)

    bot, _, ledger = make(tmp_path, submit=True, model=Rerouted("unused", model_name="the-one-asked-for"))
    run(bot, questions()[:1])
    assert next(ledger.records())["model"] == "provider/the-one-that-answered"


def test_a_question_with_no_source_is_counted_apart_from_a_fault(tmp_path):
    bot, _, _ = make(tmp_path, submit=False, sources=())
    reports = run(bot, questions())
    assert len(bot.no_source) == 3 and all(isinstance(r, BaseException) for r in reports)


def test_a_capped_route_is_asked_once_and_never_again_in_the_run(tmp_path):
    class Capped(RealishModel):
        calls = 0

        def complete(self, prompt):
            type(self).calls += 1
            raise ModelCapReachedError("the fleet route answered HTTP 429")

    budget = RunBudget(max_questions=10, max_cost_usd=1.0)
    bot, fake, ledger = make(tmp_path, submit=True, budget=budget, model=Capped("unused"))
    reports = run(bot, questions())
    assert all(isinstance(r, BaseException) for r in reports)
    assert budget.closed_reason and "429" in budget.closed_reason
    assert Capped.calls == 1, "after one cap answer the other questions must not call the route"
    assert list(ledger.records()) == [] and fake.predictions == []


def dated_question(**extra):
    from datetime import UTC, datetime

    fields = json.loads((FIXTURES / "metaculus" / "questions.json").read_text("utf-8"))[0]
    return BinaryQuestion(
        **{**fields, **extra},
        close_time=datetime(2026, 12, 30, 23, 0, tzinfo=UTC),
        scheduled_resolution_time=datetime(2027, 1, 2, 12, 0, tzinfo=UTC),
    )


def test_the_prompt_carries_the_resolution_criteria_and_the_dates_the_question_gives(tmp_path):
    bot, _, ledger = make(tmp_path, submit=False)
    run(bot, [dated_question(fine_print="Counts only if signed by the President.")])
    prompt = bot._model.prompts[0]
    assert "How it resolves:\nResolves Yes if such a law is passed before January 1, 2027." in prompt
    assert "Counts only if signed by the President." in prompt
    assert "The question closes on: 2026-12-30\nIt resolves by: 2027-01-02\n" in prompt
    assert next(ledger.records())["resolves_by"] == "2027-01-02"


def test_a_question_that_carries_no_date_is_given_none_in_the_prompt(tmp_path):
    bot, _, ledger = make(tmp_path, submit=False)
    run(bot, questions()[:1])
    prompt = bot._model.prompts[0]
    assert "closes on" not in prompt and "resolves by" not in prompt and "None" not in prompt
    assert next(ledger.records())["resolves_by"] is None


def test_the_prompt_is_pinned_so_a_change_of_wording_is_a_change_of_method():
    """These hashes are of the whole prompt under method-v3, kept by method-v4, which changed the research and not
    the words. If one moves, the prompt changed: bump
    METHOD_VERSION (AGENTS.md rule 7) and only then write the new hash here."""
    import hashlib
    from datetime import date

    from forecast_bot.forecaster import binary_prompt

    def pinned(**extra):
        prompt = binary_prompt(
            question="Will it rain in the fixture town before 2027?",
            background="A made-up question.",
            criteria="Resolves Yes if rain is recorded.",
            sources=[SOURCE],
            today=date(2026, 12, 25),
            **extra,
        )
        return hashlib.sha256(prompt.encode("utf-8")).hexdigest()

    assert config.METHOD_VERSION == "method-v4"
    assert pinned() == PROMPT_HASHES["no dates"]
    assert pinned(closes="2026-12-30", resolves="2027-01-02") == PROMPT_HASHES["close and resolution dates"]
    assert pinned(dates=["2027-01-19", "2027-03-20"], closes="2026-12-31") == PROMPT_HASHES["dated answers"]


PROMPT_HASHES = {
    "no dates": "de1f0115249cc470569eb975d6ba0ea7b5c30b3c0eda9b1b06dfa115412218b3",
    "close and resolution dates": "5fde0aa878bc1e5fdb082f7cc6209bf151dd51151a4d6b92121c84433e234c91",
    "dated answers": "300194ba0d4708d037e2fc18ec7cee19446787425c1bde373036cb5c7dc1fff9",
}

LEAK = "csrf-and-token-looking-text-that-must-not-reach-a-public-log"


def metaculus_refusal(status=403):
    import requests

    response = requests.Response()
    response.status_code, response.reason, response.url = status, "Forbidden", "https://www.metaculus.com/api/x/"
    response._content = json.dumps({"detail": LEAK}).encode()
    return response


def test_a_post_metaculus_refuses_says_the_status_code_and_never_the_body(tmp_path):
    import requests

    class Refusing(FakeMetaculus):
        def post_binary_question_prediction(self, question_id, prediction_in_decimal):
            response = metaculus_refusal(403)
            raise requests.exceptions.HTTPError(f"HTTPError. Response text: {response.text}", response=response)

    bot, fake, ledger = make(tmp_path, submit=True)
    bot.metaculus_client = Refusing(tmp_path / "ledger.jsonl")
    reports = run(bot, questions()[:1])
    error = reports[0]
    assert isinstance(error, BaseException)
    chain, seen = [], error
    while seen is not None:
        chain.append(f"{seen!r} {seen}")
        seen = seen.__cause__ or (None if seen.__suppress_context__ else seen.__context__)
    assert "HTTP 403" in str(error) and "Nothing was posted" in str(error)
    assert all(LEAK not in text for text in chain), "a traceback would print every error in the chain"
    assert [r["kind"] for r in ledger.records()] == ["forecast"]


def test_a_failed_comment_warns_with_the_status_code_and_never_the_body(tmp_path):
    import requests

    class NoComments(FakeMetaculus):
        def post_question_comment(self, post_id, comment):
            raise requests.exceptions.HTTPError(f"Response text: {LEAK}", response=metaculus_refusal(429))

    bot, fake, ledger = make(tmp_path, submit=True)
    bot.metaculus_client = NoComments(tmp_path / "ledger.jsonl")
    run(bot, questions()[:1])
    assert len(bot.warnings) == 1 and "comment failed (HTTP 429)" in bot.warnings[0] and LEAK not in bot.warnings[0]


def test_forecasting_tools_own_log_line_for_a_refused_request_loses_its_body(caplog):
    """forecasting-tools logs the whole answer before it raises. That line goes to the runner log, which is public."""
    import logging

    import requests
    from forecasting_tools.util.misc import raise_for_status_with_additional_info

    with caplog.at_level(logging.DEBUG), pytest.raises(requests.exceptions.HTTPError):
        raise_for_status_with_additional_info(metaculus_refusal(403))
    assert caplog.records, "the library still logs a line"
    assert LEAK not in caplog.text
    assert "Metaculus answered HTTP 403. The body of its answer is not printed." in caplog.text


def test_metaculus_failing_to_be_read_is_a_plain_refusal_with_no_body(tmp_path, monkeypatch, capsys):
    import forecasting_tools
    import requests

    from forecast_bot.cli import main

    def refuse(self, tournament):
        response = metaculus_refusal(401)
        raise requests.exceptions.HTTPError(f"Response text: {response.text}", response=response)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(forecasting_tools.MetaculusClient, "get_all_open_questions_from_tournament", refuse)
    assert main(["metaculus", "--research", "fixture"], env={config.SECRET_METACULUS_TOKEN: "t"}) == 2
    said = capsys.readouterr()
    assert "Metaculus could not be read (HTTP 401)" in said.err and LEAK not in said.err + said.out

import json

import pytest

from conftest import FIXTURES
from forecast_bot import config
from forecast_bot.forecaster import ask
from forecast_bot.guardrails import BudgetExceededError, RunBudget
from forecast_bot.model_client import (
    FixtureModelClient,
    FleetRouteModelClient,
    ModelCapReachedError,
    ModelError,
    PaidCallsNotAllowedError,
    UnverifiedRouteError,
)
from forecast_bot.research import Source

TOKEN = "test-token-value-never-real"
ANSWER = (FIXTURES / "fleet" / "answer-from-document.json").read_bytes()
SOURCE = Source("https://en.wikipedia.org/wiki/Example", "Example", "2026-12-25T00:00:00Z")
ENV = {
    config.VAR_CONTROL_CENTER_URL: "https://control.example",
    config.SECRET_FLEET_MODEL_TOKEN: TOKEN,
    config.VAR_FLEET_ROUTE_CONFIRMED: "2026-12-25",
    config.VAR_ALLOW_PAID_MODEL_CALLS: "true",
}


def client(transport, confirmed="2026-12-25", model_name="cheap-model", paid="true"):
    return FleetRouteModelClient(
        base_url="https://control.example",
        token=TOKEN,
        model_name=model_name,
        shape_confirmed=confirmed,
        paid_calls_allowed=paid,
        transport=transport,
    )


def answers(*replies):
    """A transport that gives each reply in turn and counts the calls made."""
    queue, calls = list(replies), []

    def transport(url, headers, body, timeout):
        calls.append(json.loads(body))
        return queue.pop(0)

    return transport, calls


def test_the_names_are_the_ones_the_route_was_registered_under():
    assert config.SECRET_FLEET_MODEL_TOKEN == "FLEET_MODEL_TOKEN"
    assert config.FLEET_CALLER == "forecasting-bot" and config.FLEET_JOB == "draft"
    assert config.VAR_ALLOW_PAID_MODEL_CALLS == "ALLOW_PAID_MODEL_CALLS"
    assert config.ALLOW_PAID_MODEL_CALLS_VALUE == "true"


def test_the_fleet_route_refuses_to_run_until_its_shape_is_confirmed():
    with pytest.raises(UnverifiedRouteError, match="fleet-models.md"):
        client(lambda *a: (200, b"{}"), confirmed=None)


@pytest.mark.parametrize("value", [None, "", "yes", "True", "TRUE", " true", "true ", "1", "false"])
def test_the_fleet_route_is_refused_unless_paid_calls_are_allowed_by_exactly_true(value):
    transport, calls = answers((200, ANSWER))
    with pytest.raises(PaidCallsNotAllowedError, match=config.VAR_ALLOW_PAID_MODEL_CALLS):
        client(transport, paid=value)
    env = {**ENV}
    del env[config.VAR_ALLOW_PAID_MODEL_CALLS]
    if value is not None:
        env[config.VAR_ALLOW_PAID_MODEL_CALLS] = value
    with pytest.raises(PaidCallsNotAllowedError) as error:
        FleetRouteModelClient.from_env(env, transport=transport)
    assert config.VAR_ALLOW_PAID_MODEL_CALLS in str(error.value) and TOKEN not in str(error.value)
    assert ("missing" in str(error.value)) is (value is None)
    assert calls == [], "the refusal comes before any model call"


def test_the_paid_calls_refusal_comes_first_whatever_else_is_missing():
    with pytest.raises(PaidCallsNotAllowedError, match="missing"):
        FleetRouteModelClient.from_env({})


def test_from_env_names_what_is_missing_and_never_a_value():
    with pytest.raises(ModelError) as error:
        FleetRouteModelClient.from_env(
            {config.SECRET_FLEET_MODEL_TOKEN: TOKEN, config.VAR_ALLOW_PAID_MODEL_CALLS: "true"}
        )
    assert config.VAR_CONTROL_CENTER_URL in str(error.value)
    assert TOKEN not in str(error.value)
    with pytest.raises(ModelError, match=config.SECRET_FLEET_MODEL_TOKEN):
        FleetRouteModelClient.from_env({k: v for k, v in ENV.items() if k != config.SECRET_FLEET_MODEL_TOKEN})


def test_it_posts_to_the_route_of_the_caller_forecasting_bot_with_the_token_as_a_bearer():
    seen = {}

    def transport(url, headers, body, timeout):
        seen.update(url=url, headers=headers, body=json.loads(body))
        return 200, ANSWER

    reply = FleetRouteModelClient.from_env(ENV, transport=transport).complete("hello")
    assert seen["url"] == "https://control.example/api/models/forecasting-bot"
    assert seen["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert reply.text.endswith("Probability: 40%") and reply.cost_usd == 0.002


def test_the_request_is_the_shape_the_routes_document_gives():
    transport, calls = answers((200, ANSWER))
    reply = client(transport).complete("the prompt")
    assert calls == [
        {
            "job": "draft",
            "user": "the prompt",
            "max_tokens": config.FLEET_MAX_TOKENS,
            "label": "forecast",
            "model": "cheap-model",
        }
    ]
    assert set(calls[0]) <= {"job", "system", "user", "max_tokens", "json", "label", "model"}
    assert reply.text.endswith("Probability: 40%") and reply.cost_usd == 0.002
    assert reply.model == "provider/example-cheap-model", "the reply names the model that answered"


def test_the_fixture_answer_is_the_shape_the_routes_document_gives():
    payload = json.loads(ANSWER)
    assert set(payload) == {"ok", "model", "text", "usage", "cost_usd"} and payload["ok"] is True
    assert set(payload["usage"]) == {"input_tokens", "output_tokens"}


def test_with_no_model_named_the_route_picks_and_the_reply_says_which():
    transport, _ = answers((200, ANSWER))
    unnamed = client(transport, model_name=None)
    assert "model" not in json.loads(unnamed._build_request("x")) and "draft" in unnamed.model_name
    assert unnamed.complete("x").model == "provider/example-cheap-model"


def test_the_cost_the_route_reports_is_what_the_runs_cost_cap_counts():
    transport, calls = answers(*[(200, ANSWER)] * 3)
    budget = RunBudget(max_questions=10, max_cost_usd=0.012)
    model = client(transport)
    ask(model, budget, "one", [SOURCE], "q1")
    assert budget.cost_usd == pytest.approx(0.002) and budget.model_calls == 1
    ask(model, budget, "two", [SOURCE], "q2")
    assert budget.cost_usd == pytest.approx(0.004), "the answer's cost_usd, not the assumed price of 0.01"
    with pytest.raises(BudgetExceededError, match="cost cap"):
        ask(model, budget, "three", [SOURCE], "q3")
    assert len(calls) == 2


@pytest.mark.parametrize("code", ["daily_cap_reached", "monthly_ceiling_reached"])
def test_a_cap_is_its_own_error_is_never_retried_and_ends_the_runs_model_calls(code):
    transport, calls = answers((429, json.dumps({"ok": False, "error": code}).encode()), (200, ANSWER), (200, ANSWER))
    model, budget = client(transport), RunBudget(max_questions=10, max_cost_usd=1.0)
    with pytest.raises(BudgetExceededError, match=f"HTTP 429 .{code}."):
        ask(model, budget, "one", [SOURCE], "q1")
    assert len(calls) == 1, "a 429 is not tried again"
    with pytest.raises(BudgetExceededError, match="no further model call"):
        ask(model, budget, "two", [SOURCE], "q2")
    assert len(calls) == 1 and budget.closed_reason and budget.cost_usd == 0
    with pytest.raises(ModelCapReachedError):
        client(lambda *a: (429, b"")).complete("hello")


def test_a_provider_failure_is_tried_once_more_and_then_given_up():
    failed = (502, b'{"ok":false,"error":"provider_timeout"}')
    transport, calls = answers(failed, (200, ANSWER))
    assert client(transport).complete("hello").cost_usd == 0.002
    assert len(calls) == 2, "the route had already tried twice; one more try here"
    transport, calls = answers(failed, failed, (200, ANSWER))
    with pytest.raises(ModelError, match="HTTP 502 .provider_timeout. on each of 2 tries") as error:
        client(transport).complete("hello")
    assert len(calls) == 2, "at most one more try, never a third"
    assert not isinstance(error.value, ModelCapReachedError)


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (400, "invalid_request"),
        (400, "model_not_allowed"),
        (400, "model_not_priced"),
        (401, "unauthorized"),
        (404, None),
        (503, "ledger_unreadable"),
        (503, "not_configured"),
        (500, None),
    ],
)
def test_every_other_error_is_an_error_at_once_and_is_not_tried_again(status, code):
    body = json.dumps({"ok": False, "error": code}).encode() if code else b"Not found"
    transport, calls = answers((status, body), (200, ANSWER))
    with pytest.raises(ModelError, match=f"HTTP {status}") as error:
        client(transport).complete("hello")
    assert len(calls) == 1
    assert (code or "no code this client knows") in str(error.value)
    assert not isinstance(error.value, ModelCapReachedError)


def test_an_error_names_only_a_code_from_the_documents_list_never_the_body():
    leaky = json.dumps({"ok": False, "error": f"echo Bearer {TOKEN}", "detail": TOKEN}).encode()
    for status in (400, 401, 429, 500, 502):
        with pytest.raises(ModelError) as error:
            client(lambda *a, status=status: (status, leaky)).complete("hello")
        assert TOKEN not in str(error.value) and "echo" not in str(error.value)
        assert "no code this client knows" in str(error.value)
    with pytest.raises(ModelError, match="provider_503"):
        client(lambda *a: (502, b'{"error":"provider_503"}')).complete("hello")


def test_a_200_must_say_ok_true_and_carry_text():
    for body in (
        b'{"ok":false,"text":"Probability: 40%"}',
        b'{"text":"Probability: 40%"}',
        b'{"ok":"true","text":"x"}',
    ):
        with pytest.raises(ModelError, match="without ok true"):
            client(lambda *a, body=body: (200, body)).complete("hello")
    with pytest.raises(ModelError, match="not JSON"):
        client(lambda *a: (200, b"<html>error</html>")).complete("hello")
    with pytest.raises(ModelError, match="text field"):
        client(lambda *a: (200, b'{"ok":true}')).complete("hello")


def test_the_token_never_appears_in_a_message_or_a_repr():
    c = client(lambda *a: (500, f"echo {TOKEN}".encode()))
    assert TOKEN not in repr(c)
    with pytest.raises(ModelError) as error:
        c.complete("hello")
    assert TOKEN not in str(error.value)


def test_plain_http_is_refused():
    with pytest.raises(ModelError, match="https"):
        FleetRouteModelClient(
            base_url="http://control.example",
            token=TOKEN,
            model_name="m",
            shape_confirmed="yes",
            paid_calls_allowed="true",
        )


def test_the_fixture_client_costs_nothing_and_says_it_is_a_fixture():
    fixture = FixtureModelClient("Probability: 50%")
    assert fixture.is_fixture and fixture.complete("x").cost_usd == 0.0 and fixture.prompts == ["x"]

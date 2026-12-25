import json

import pytest

from conftest import FIXTURES
from forecast_bot import config
from forecast_bot.model_client import (
    FixtureModelClient,
    FleetRouteModelClient,
    ModelCapReachedError,
    ModelError,
    UnverifiedRouteError,
)

BEARER = "test-bearer-value-never-real"


ANSWER = (FIXTURES / "fleet" / "answer-from-document.json").read_bytes()


def client(transport, confirmed="2026-12-25", model_name="cheap-model"):
    return FleetRouteModelClient(
        base_url="https://control.example",
        caller="forecasting-bot",
        bearer=BEARER,
        model_name=model_name,
        shape_confirmed=confirmed,
        transport=transport,
    )


def test_the_fleet_route_refuses_to_run_until_its_shape_is_confirmed():
    with pytest.raises(UnverifiedRouteError, match="fleet-models.md"):
        client(lambda *a: (200, b"{}"), confirmed=None)


def test_from_env_names_what_is_missing_and_never_a_value():
    with pytest.raises(ModelError) as error:
        FleetRouteModelClient.from_env({config.SECRET_FLEET_BEARER: BEARER})
    assert config.VAR_CONTROL_CENTER_URL in str(error.value)
    assert BEARER not in str(error.value)


def test_it_posts_to_the_callers_own_route_with_its_bearer():
    seen = {}

    def transport(url, headers, body, timeout):
        seen.update(url=url, headers=headers, body=json.loads(body))
        return 200, json.dumps({"text": "Probability: 40%", "model": "cheap-model", "cost_usd": 0.002}).encode()

    reply = client(transport).complete("hello")
    assert seen["url"] == "https://control.example/api/models/forecasting-bot"
    assert seen["headers"]["Authorization"] == f"Bearer {BEARER}"
    assert reply.text == "Probability: 40%" and reply.cost_usd == 0.002


def test_the_request_is_the_shape_the_routes_document_gives():
    seen = {}

    def transport(url, headers, body, timeout):
        seen["body"] = json.loads(body)
        return 200, ANSWER

    reply = client(transport).complete("the prompt")
    assert seen["body"] == {
        "job": "draft",
        "user": "the prompt",
        "max_tokens": config.FLEET_MAX_TOKENS,
        "label": "forecast",
        "model": "cheap-model",
    }
    assert "prompt" not in seen["body"], "the route reads `user`; `prompt` was the first guess and was wrong"
    assert reply.text.endswith("Probability: 40%") and reply.cost_usd == 0.002
    assert reply.model == "provider/example-cheap-model", "the reply names the model that answered"


def test_with_no_model_named_the_route_picks_and_the_reply_says_which():
    seen = {}

    def transport(url, headers, body, timeout):
        seen["body"] = json.loads(body)
        return 200, ANSWER

    unnamed = client(transport, model_name=None)
    assert "model" not in json.loads(unnamed._build_request("x")) and "draft" in unnamed.model_name
    assert unnamed.complete("x").model == "provider/example-cheap-model"


def test_from_env_does_not_need_a_model_name():
    env = {
        config.VAR_CONTROL_CENTER_URL: "https://control.example",
        config.VAR_FLEET_CALLER: "forecasting-bot",
        config.SECRET_FLEET_BEARER: BEARER,
        config.VAR_FLEET_ROUTE_CONFIRMED: "2026-12-25",
    }
    assert FleetRouteModelClient.from_env(env, transport=lambda *a: (200, ANSWER)).complete("x").cost_usd == 0.002


def test_a_cap_is_its_own_error_so_a_run_can_stop_asking():
    with pytest.raises(ModelCapReachedError, match="HTTP 429"):
        client(lambda *a: (429, b'{"error":"daily_cap_reached"}')).complete("hello")


def test_a_refusal_is_an_error_not_a_reply():
    with pytest.raises(ModelError, match="HTTP 502") as error:
        client(lambda *a: (502, b'{"error":"provider_error"}')).complete("hello")
    assert not isinstance(error.value, ModelCapReachedError)
    with pytest.raises(ModelError, match="without ok"):
        client(lambda *a: (200, b'{"ok":false,"text":"Probability: 40%"}')).complete("hello")


def test_a_200_with_an_error_page_is_an_error_not_a_reply():
    with pytest.raises(ModelError, match="not JSON"):
        client(lambda *a: (200, b"<html>error</html>")).complete("hello")
    with pytest.raises(ModelError, match="text field"):
        client(lambda *a: (200, b'{"ok":true}')).complete("hello")


def test_the_bearer_never_appears_in_a_message_or_a_repr():
    c = client(lambda *a: (500, f"echo {BEARER}".encode()))
    assert BEARER not in repr(c)
    with pytest.raises(ModelError) as error:
        c.complete("hello")
    assert BEARER not in str(error.value)


def test_plain_http_is_refused():
    with pytest.raises(ModelError, match="https"):
        FleetRouteModelClient(
            base_url="http://control.example", caller="c", bearer=BEARER, model_name="m", shape_confirmed="yes"
        )


def test_the_fixture_client_costs_nothing_and_says_it_is_a_fixture():
    fixture = FixtureModelClient("Probability: 50%")
    assert fixture.is_fixture and fixture.complete("x").cost_usd == 0.0 and fixture.prompts == ["x"]

import json

import pytest

from forecast_bot import config
from forecast_bot.model_client import FixtureModelClient, FleetRouteModelClient, ModelError, UnverifiedRouteError

BEARER = "test-bearer-value-never-real"


def client(transport, confirmed="2026-12-25"):
    return FleetRouteModelClient(
        base_url="https://control.example",
        caller="forecasting-bot",
        bearer=BEARER,
        model_name="cheap-model",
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


def test_a_refusal_or_a_cap_is_an_error_not_a_reply():
    with pytest.raises(ModelError, match="HTTP 429"):
        client(lambda *a: (429, b'{"error":"daily cap"}')).complete("hello")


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

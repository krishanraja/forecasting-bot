"""The one door to a language model.

The bot never holds a provider key. It asks for text through `ModelClient`, which has two implementations:

- `FixtureModelClient`: canned replies, for tests and for a smoke run that proves the pipe. Its forecasts are
  never submitted (see guardrails.submission_allowed).
- `FleetRouteModelClient`: Control Center's fleet model route, POST {CONTROL_CENTER_URL}/api/models/<caller>
  on this repository's own caller bearer, inside that caller's daily cap.

UNVERIFIED AGAINST THE LIVE ROUTE. The request body and the response fields below were compared on 2026-12-25
with control-center docs/app/everywhere/fleet-models.md (control-center commit 9807a4f), a private document,
and corrected to match it. No call has ever been made: this repository is not a registered caller and holds no
bearer. A document can lag its code, so `FleetRouteModelClient` still refuses to make a call until the
variable FLEET_ROUTE_SHAPE_CONFIRMED is set, which a person does only after reading that document again and
checking `_build_request` and `_parse_response` against it. The first call after that is a dry run.

The route has a daily cap for each caller and a monthly ceiling for the fleet, and answers HTTP 429 at either.
A 429 ends the run's model calls (`ModelCapReachedError`); it is never retried question after question.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

from . import config


class ModelError(Exception):
    pass


class UnverifiedRouteError(ModelError):
    pass


class ModelCapReachedError(ModelError):
    """The route said the caller's cap or the fleet's ceiling is reached. No further call is made this run."""


@dataclass(frozen=True)
class ModelReply:
    text: str
    model: str
    cost_usd: float | None  # None when the route did not say; the budget then counts the assumed price.


class ModelClient(Protocol):
    is_fixture: bool
    model_name: str

    def complete(self, prompt: str) -> ModelReply: ...


class FixtureModelClient:
    """Replies from a function or a fixed string. No network, no key, no cost."""

    is_fixture = True

    def __init__(self, reply: str | Callable[[str], str], model_name: str = "fixture-model") -> None:
        self._reply = reply
        self.model_name = model_name
        self.prompts: list[str] = []

    def complete(self, prompt: str) -> ModelReply:
        self.prompts.append(prompt)
        text = self._reply(prompt) if callable(self._reply) else self._reply
        return ModelReply(text=text, model=self.model_name, cost_usd=0.0)


Transport = Callable[[str, dict[str, str], bytes, float], tuple[int, bytes]]


def _urllib_transport(url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - https only, checked below
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


class FleetRouteModelClient:
    """Control Center's fleet model route. UNVERIFIED request and response shape; see the module docstring."""

    is_fixture = False

    def __init__(
        self,
        *,
        base_url: str,
        caller: str,
        bearer: str,
        model_name: str | None,
        shape_confirmed: str | None,
        transport: Transport = _urllib_transport,
        timeout_seconds: float = 120.0,
        max_tokens: int = config.FLEET_MAX_TOKENS,
    ) -> None:
        if not shape_confirmed:
            raise UnverifiedRouteError(
                f"the fleet route's request and response shape is unverified. Check _build_request and "
                f"_parse_response in model_client.py against control-center docs/app/everywhere/fleet-models.md, "
                f"then set the variable {config.VAR_FLEET_ROUTE_CONFIRMED} to the date you checked."
            )
        if not base_url.startswith("https://"):
            raise ModelError("the Control Center URL must be https")
        if not caller or not bearer:
            raise ModelError("the fleet route needs a caller and a bearer")
        self._url = f"{base_url.rstrip('/')}/api/models/{caller}"
        self._bearer = bearer
        # With no model named, the route picks its default for the job. The ledger records the model the
        # route says answered (ModelReply.model), so this label is only what a run prints before any call.
        self._model = model_name or None
        self.model_name = model_name or f"fleet-route-default-for-job-{config.FLEET_JOB}"
        self._max_tokens = max_tokens
        self._transport = transport
        self._timeout = timeout_seconds

    @classmethod
    def from_env(cls, env: Mapping[str, str], transport: Transport = _urllib_transport) -> FleetRouteModelClient:
        missing = [
            name
            for name in (
                config.VAR_CONTROL_CENTER_URL,
                config.VAR_FLEET_CALLER,
                config.SECRET_FLEET_BEARER,
            )
            if not env.get(name)
        ]
        if missing:
            raise ModelError(f"not set: {', '.join(missing)}")
        return cls(
            base_url=env[config.VAR_CONTROL_CENTER_URL],
            caller=env[config.VAR_FLEET_CALLER],
            bearer=env[config.SECRET_FLEET_BEARER],
            model_name=env.get(config.VAR_FLEET_MODEL),
            shape_confirmed=env.get(config.VAR_FLEET_ROUTE_CONFIRMED),
            transport=transport,
        )

    # UNVERIFIED AGAINST THE LIVE ROUTE. From the document: a chat request is {job, system, user, max_tokens,
    # json, label}, with `model` optional and, when given, one of the route's allowed models.
    def _build_request(self, prompt: str) -> bytes:
        body: dict[str, object] = {
            "job": config.FLEET_JOB,
            "user": prompt,
            "max_tokens": self._max_tokens,
            "label": config.FLEET_LABEL,
        }
        if self._model:
            body["model"] = self._model
        return json.dumps(body).encode("utf-8")

    # UNVERIFIED AGAINST THE LIVE ROUTE. From the document: the answer is {ok, model, text, usage, cost_usd}.
    def _parse_response(self, payload: object) -> ModelReply:
        if not isinstance(payload, dict) or payload.get("ok") is False:
            raise ModelError("the fleet route answered 200 without ok; no reply was used")
        if not isinstance(payload.get("text"), str) or not payload["text"].strip():
            raise ModelError("the fleet route answered without a text field; its shape is not what this client expects")
        cost = payload.get("cost_usd")
        return ModelReply(
            text=payload["text"],
            model=str(payload.get("model") or self.model_name),
            cost_usd=float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None,
        )

    def complete(self, prompt: str) -> ModelReply:
        headers = {"Authorization": f"Bearer {self._bearer}", "Content-Type": "application/json"}
        status, body = self._transport(self._url, headers, self._build_request(prompt), self._timeout)
        # The status code alone proves nothing: read the body. The body is never echoed, in case it repeats a header.
        if status == 429:
            raise ModelCapReachedError(
                "the fleet route answered HTTP 429: the caller's daily cap or the fleet's monthly ceiling is "
                "reached. No further model call is made in this run"
            )
        if status != 200:
            raise ModelError(
                f"the fleet route answered HTTP {status} (a cap, a refusal or an error); no reply was used"
            )
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ModelError("the fleet route answered 200 with a body that is not JSON") from error
        return self._parse_response(payload)

    def __repr__(self) -> str:  # never show the bearer
        return f"FleetRouteModelClient(url={self._url!r}, model={self.model_name!r})"

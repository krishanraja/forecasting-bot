"""The one door to a language model.

The bot never holds a provider key. It asks for text through `ModelClient`, which has two implementations:

- `FixtureModelClient`: canned replies, for tests and for a smoke run that proves the pipe. Its forecasts are
  never submitted (see guardrails.submission_allowed).
- `FleetRouteModelClient`: Control Center's fleet model route, POST {CONTROL_CENTER_URL}/api/models/forecasting-bot
  with the header `Authorization: Bearer <FLEET_MODEL_TOKEN>`, inside that caller's daily cap.

The shape. The request body and the answer below were confirmed against Control Center's document
(docs/app/everywhere/fleet-models.md, a private document) on 2026-12-25:

  request   {"job": "draft"|"read", "system"?, "user", "max_tokens", "json"?, "label"?, "model"?}
  answer    {"ok": true, "model", "text", "usage": {"input_tokens", "output_tokens"}, "cost_usd"}
  errors    400 invalid_request, model_not_allowed, model_not_priced; 401 unauthorized; 404 unknown caller;
            429 daily_cap_reached, monthly_ceiling_reached; 503 ledger_unreadable, not_configured;
            502 provider_*, empty_response

THE FIRST LIVE CALL IS STILL UNPROVEN. No call has ever been made: this repository is not a registered caller
and holds no token. A document can lag its code, so two gates stay shut until a person opens them:

- FLEET_ROUTE_SHAPE_CONFIRMED, the date someone last checked `_build_request` and `_parse_response` against
  that document. Unset, the client refuses to exist.
- ALLOW_PAID_MODEL_CALLS, which must be exactly "true". A call on this route costs money in a dry run too,
  so this is apart from the submission switch. Unset, the client refuses before any call.

A 429 ends the run's model calls (`ModelCapReachedError`); it is never retried. A 502 means the provider
failed after the route had already tried twice, so this client tries once more and then gives up. Nothing
else is retried. An error's body is never echoed: only its status and a code from the fixed list above.
"""

from __future__ import annotations

import json
import re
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


class PaidCallsNotAllowedError(ModelError):
    """The fleet route costs money and the variable that allows spending is not set."""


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


# Error codes the route's document lists. A code outside this list is never printed, whatever the body holds.
_KNOWN_ERROR_CODES = frozenset(
    {
        "invalid_request",
        "model_not_allowed",
        "model_not_priced",
        "unauthorized",
        "daily_cap_reached",
        "monthly_ceiling_reached",
        "ledger_unreadable",
        "not_configured",
        "provider_timeout",
        "provider_error",
        "empty_response",
    }
)
_PROVIDER_STATUS_CODE = re.compile(r"^provider_[0-9]{3}$")
_WHAT_A_STATUS_MEANS = {
    400: "the route refused the request or the model",
    401: "the route did not accept this caller's token",
    404: "the route does not know this caller",
    502: "the model provider failed",
    503: "the route could not check its ledger or has no provider set up",
}
MAX_TRIES_ON_PROVIDER_FAILURE = 2  # the route has already tried twice itself; one more try here, then stop


def _error_code(body: bytes) -> str:
    """The route's error code if it is one the document lists, else a fixed phrase. Never the body itself."""
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return "no code this client knows"
    code = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(code, str) and (code in _KNOWN_ERROR_CODES or _PROVIDER_STATUS_CODE.match(code)):
        return code
    return "no code this client knows"


class FleetRouteModelClient:
    """Control Center's fleet model route. Shape confirmed against its document; first called live 2026-12-27."""

    is_fixture = False

    def __init__(
        self,
        *,
        base_url: str,
        token: str,
        model_name: str | None,
        shape_confirmed: str | None,
        paid_calls_allowed: str | None,
        transport: Transport = _urllib_transport,
        timeout_seconds: float = 120.0,
        max_tokens: int = config.FLEET_MAX_TOKENS,
    ) -> None:
        if paid_calls_allowed != config.ALLOW_PAID_MODEL_CALLS_VALUE:
            raise PaidCallsNotAllowedError(
                f"the fleet route costs money on every call, in a dry run too, and the repository variable "
                f"{config.VAR_ALLOW_PAID_MODEL_CALLS} is not exactly '{config.ALLOW_PAID_MODEL_CALLS_VALUE}'. "
                f"No model call was made."
            )
        if not shape_confirmed:
            raise UnverifiedRouteError(
                f"the fleet route stays shut until the variable {config.VAR_FLEET_ROUTE_CONFIRMED} holds the date "
                f"its shape was last checked. Check _build_request and _parse_response in model_client.py against "
                f"control-center docs/app/everywhere/fleet-models.md (last checked 2026-12-25), then set it. "
                f"No model call was made."
            )
        if not base_url.startswith("https://"):
            raise ModelError("the Control Center URL must be https")
        if not token:
            raise ModelError(f"the fleet route needs {config.SECRET_FLEET_MODEL_TOKEN}")
        self._url = f"{base_url.rstrip('/')}/api/models/{config.FLEET_CALLER}"
        self._token = token
        # With no model named, the route picks its default for the job. The ledger records the model the
        # route says answered (ModelReply.model), so this label is only what a run prints before any call.
        self._model = model_name or None
        self.model_name = model_name or f"fleet-route-default-for-job-{config.FLEET_JOB}"
        self._max_tokens = max_tokens
        self._transport = transport
        self._timeout = timeout_seconds

    @classmethod
    def from_env(cls, env: Mapping[str, str], transport: Transport = _urllib_transport) -> FleetRouteModelClient:
        allowed = env.get(config.VAR_ALLOW_PAID_MODEL_CALLS)
        if allowed != config.ALLOW_PAID_MODEL_CALLS_VALUE:
            # Said first, and by name, so a run that would spend stops here whatever else is or is not set.
            raise PaidCallsNotAllowedError(
                f"the fleet route costs money on every call, in a dry run too, and the repository variable "
                f"{config.VAR_ALLOW_PAID_MODEL_CALLS} is {'missing' if allowed is None else 'not'}"
                f"{'' if allowed is None else ' exactly ' + repr(config.ALLOW_PAID_MODEL_CALLS_VALUE)}. "
                f"No model call was made."
            )
        missing = [
            name for name in (config.VAR_CONTROL_CENTER_URL, config.SECRET_FLEET_MODEL_TOKEN) if not env.get(name)
        ]
        if missing:
            raise ModelError(f"not set: {', '.join(missing)}")
        return cls(
            base_url=env[config.VAR_CONTROL_CENTER_URL],
            token=env[config.SECRET_FLEET_MODEL_TOKEN],
            model_name=env.get(config.VAR_FLEET_MODEL),
            shape_confirmed=env.get(config.VAR_FLEET_ROUTE_CONFIRMED),
            paid_calls_allowed=allowed,
            transport=transport,
        )

    # From the document, confirmed 2026-12-25: a chat request is {job, system?, user, max_tokens, json?, label?,
    # model?}. `model`, when given, must be one of the route's allowed models. `system` and `json` are not used.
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

    # From the document, confirmed 2026-12-25: the answer is {ok: true, model, text, usage, cost_usd}.
    def _parse_response(self, payload: object) -> ModelReply:
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            raise ModelError("the fleet route answered 200 without ok true; no reply was used")
        if not isinstance(payload.get("text"), str) or not payload["text"].strip():
            raise ModelError("the fleet route answered without a text field; its shape is not what this client expects")
        cost = payload.get("cost_usd")
        return ModelReply(
            text=payload["text"],
            model=str(payload.get("model") or self.model_name),
            # The route's own count of what the call cost. The run's cost cap adds it up (guardrails.RunBudget).
            cost_usd=float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None,
        )

    def complete(self, prompt: str) -> ModelReply:
        headers = {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"}
        request = self._build_request(prompt)
        for attempt in range(1, MAX_TRIES_ON_PROVIDER_FAILURE + 1):
            status, body = self._transport(self._url, headers, request, self._timeout)
            # The status code alone proves nothing: read the body. An error's body is never echoed, in case it
            # repeats a header; only a code from the document's own list is named.
            if status == 200:
                try:
                    payload = json.loads(body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as error:
                    raise ModelError("the fleet route answered 200 with a body that is not JSON") from error
                return self._parse_response(payload)
            code = _error_code(body)
            if status == 429:
                raise ModelCapReachedError(
                    f"the fleet route answered HTTP 429 ({code}): the caller's daily cap or the fleet's monthly "
                    "ceiling is reached. No further model call is made in this run"
                )
            if status == 502 and attempt < MAX_TRIES_ON_PROVIDER_FAILURE:
                continue
            tried = f" on each of {attempt} tries" if attempt > 1 else ""
            meaning = _WHAT_A_STATUS_MEANS.get(status, "an answer this client does not know")
            raise ModelError(f"the fleet route answered HTTP {status} ({code}){tried}: {meaning}; no reply was used")
        raise ModelError("no attempt was made")

    def __repr__(self) -> str:  # never show the token
        return f"FleetRouteModelClient(url={self._url!r}, model={self.model_name!r})"

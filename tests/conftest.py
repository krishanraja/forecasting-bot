"""No test touches the network or sees a key. Both are enforced here, not trusted."""

from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
REPO = Path(__file__).parent.parent
KEYS = [
    "METACULUS_TOKEN",
    "FLEET_MODEL_TOKEN",
    "CONTROL_CENTER_URL",
    "ALLOW_REAL_SUBMISSION",
    "ALLOW_PAID_MODEL_CALLS",
    "FLEET_ROUTE_SHAPE_CONFIRMED",
    "OPENAI_API_KEY",
    "OPENROUTER_API_KEY",
    "ANTHROPIC_API_KEY",
    "PERPLEXITY_API_KEY",
    "EXA_API_KEY",
    "ASKNEWS_CLIENT_ID",
    "ASKNEWS_SECRET",
]


@pytest.fixture(autouse=True)
def no_network_and_no_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("a test tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    for name in KEYS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def question_set_payload() -> dict:
    return json.loads((FIXTURES / "forecastbench" / "2026-12-20-llm.excerpt.json").read_text("utf-8"))

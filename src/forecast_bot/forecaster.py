"""Prompt, call, parse, clip. Shared by the Metaculus bot and the ForecastBench builder."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime

from . import research
from .guardrails import BudgetExceededError, RunBudget, clip_probability, require_sources
from .model_client import ModelCapReachedError, ModelClient, ModelReply
from .research import Source


class ParseError(Exception):
    pass


# Models often set the answer in bold ("**Probability:** 12%"). The marks are layout, not meaning, so they may sit
# around the words and the number. Nothing else is let through: a range or a "less than" is still no forecast.
_M = r"[\s*_`]*"
_PROBABILITY = re.compile(rf"Probability{_M}:{_M}([0-9]{{1,3}}(?:\.[0-9]+)?){_M}%")
_DATED = re.compile(
    rf"^{_M}(\d{{4}}-\d{{2}}-\d{{2}}){_M}:{_M}([0-9]{{1,3}}(?:\.[0-9]+)?){_M}%{_M}$", re.MULTILINE
)


def parse_probability(text: str) -> float:
    """The last 'Probability: NN%' in the reply. No such line means no forecast; nothing is guessed."""
    matches = _PROBABILITY.findall(text)
    if not matches:
        raise ParseError("the reply has no line of the form 'Probability: NN%'")
    percent = float(matches[-1])
    if not 0 <= percent <= 100:
        raise ParseError(f"the reply gives {percent}%, which is not a probability")
    return clip_probability(percent / 100)


def parse_dated_probabilities(text: str, dates: list[str]) -> dict[str, float]:
    """Lines of the form 'YYYY-MM-DD: NN%'. Only the dates asked for are kept; a missing date stays missing."""
    found: dict[str, float] = {}
    for day, percent in _DATED.findall(text):
        if day in dates and 0 <= float(percent) <= 100:
            found[day] = clip_probability(float(percent) / 100)
    return found


def day_of(moment: object) -> str | None:
    """The UTC day of a close or resolution time, as YYYY-MM-DD. None when the question does not carry one."""
    if isinstance(moment, datetime):
        return (moment.astimezone(UTC) if moment.tzinfo else moment).date().isoformat()
    if isinstance(moment, str) and len(moment) >= 10:
        try:
            return day_of(datetime.fromisoformat(moment.replace("Z", "+00:00")))
        except ValueError:
            return None
    return None


def binary_prompt(
    *,
    question: str,
    background: str,
    criteria: str,
    sources: list[Source],
    today: date,
    dates: list[str] | None = None,
    closes: str | None = None,
    resolves: str | None = None,
) -> str:
    """The prompt of the method in force. Any change to its words is a new METHOD_VERSION (tests pin a hash).

    The resolution criteria are always shown ("Not stated." when the question has none). The close date and
    the resolution date are shown only when the question carries them; nothing is invented for one that does not.
    """
    labelled = (("The question closes on", closes), ("It resolves by", resolves))
    dated = [f"{label}: {value}" for label, value in labelled if value]
    when = "\n".join(dated) + "\n\n" if dated else ""
    if dates:
        answer = "Give one line for each of these dates and nothing after them, in this exact form:\n" + "\n".join(
            f"{day}: NN%" for day in dates
        )
    else:
        answer = 'The last line of your answer is: "Probability: NN%", a number from 0 to 100.'
    return (
        "You are a careful forecaster. Estimate the probability that the answer to this question is Yes.\n\n"
        f"Question:\n{question}\n\n"
        f"Background:\n{background or 'None given.'}\n\n"
        f"How it resolves:\n{criteria or 'Not stated.'}\n\n"
        f"{when}"
        f"{research.render(sources)}\n\n"
        f"Today is {today.isoformat()}.\n\n"
        "Before answering, write briefly: the time left, what happens if nothing changes, one way it ends No, "
        "one way it ends Yes. The world changes slowly most of the time, so weight the status quo.\n\n"
        f"{answer}"
    )


def ask(model: ModelClient, budget: RunBudget, prompt: str, sources: list[Source], question_id: str) -> ModelReply:
    """The only place a model is called. No sources, no call. Over budget, no call. After a cap answer, no call."""
    require_sources(sources, question_id)
    budget.reserve_call()
    try:
        reply = model.complete(prompt)
    except ModelCapReachedError as error:
        # The route is capped. Asking it again for every remaining question would only be refused again.
        budget.close(str(error))
        raise BudgetExceededError(str(error)) from error
    budget.record_call(reply.cost_usd)
    return reply

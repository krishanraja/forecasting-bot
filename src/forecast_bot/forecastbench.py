"""ForecastBench: read a question set, forecast it, build and validate a forecast set.

Formats and rules are from the ForecastBench wiki, "How to submit to ForecastBench", and its Changelog, both
read on 2026-12-25, and were checked against the real question set 2026-12-20-llm.json (485 questions):

- a question set is {forecast_due_date, question_set, questions[]}; the wiki says 500 questions, the real file
  held 485, so the count is never assumed;
- a market question has resolution_dates "N/A" and needs one forecast with resolution_date null; a dataset
  question lists its resolution dates and needs one forecast for each;
- a forecast set is {organization, model, model_organization, question_set, forecasts[]}, and each forecast is
  {id, source, forecast in [0, 1], resolution_date, reasoning};
- the file is named <forecast_due_date>.<organization>.<N>.json, N from 1 to 3;
- a model must cover at least 95% of market questions and at least 95% of dataset questions; missing
  forecasts are imputed 0.5; the model name cannot be changed once it has posted.

Uploading is not done here. The bucket and how to sign in to it arrive by email after Krish registers.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from . import config
from .forecaster import ask, binary_prompt, day_of, parse_dated_probabilities, parse_probability
from .guardrails import BudgetExceededError, RunBudget, clip_probability, require_coverage
from .ledger import ForecastEntry, Ledger, question_text_hash, utc_now
from .model_client import ModelClient
from .official import OfficialSeries
from .research import ResearchError, ResearchProvider, Source

PLATFORM = "forecastbench"
REQUIRED_QUESTION_FIELDS = (
    "id",
    "source",
    "question",
    "resolution_criteria",
    "url",
    "freeze_datetime",
    "freeze_datetime_value",
    "freeze_datetime_value_explanation",
    "source_intro",
    "resolution_dates",
)
FORECAST_SET_KEYS = {"organization", "model", "model_organization", "question_set", "forecasts"}
FORECAST_KEYS = {"id", "source", "forecast", "resolution_date", "reasoning"}
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SET_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}-llm\.json$")
# The freeze value is the platform's own probability only for market questions with these explanations.
_PROBABILITY_EXPLANATIONS = ("The market price.", "The community prediction.", "The market value.")


class FormatError(Exception):
    pass


@dataclass(frozen=True)
class Question:
    id: str
    source: str
    text: str
    resolution_criteria: str
    background: str
    url: str
    freeze_value: str
    freeze_explanation: str
    resolution_dates: tuple[str, ...]  # empty for a market question
    market_criteria: str = ""  # the market's own resolution criteria, when the question carries them
    closes: str | None = None  # the day the market closes, YYYY-MM-DD, when the question carries it

    @property
    def is_market(self) -> bool:
        return not self.resolution_dates

    @property
    def ledger_id(self) -> str:
        return f"{self.source}:{self.id}"

    def requested(self) -> list[str | None]:
        return [None] if self.is_market else list(self.resolution_dates)

    def community_prediction(self) -> float | None:
        """The market's value when the set was frozen, about 10 days before the due date. Not a live price.

        The same value is shown to the model in the prompt, so matching it shows no foresight (scorer.py).
        """
        if not self.is_market or self.freeze_explanation not in _PROBABILITY_EXPLANATIONS:
            return None
        try:
            value = float(self.freeze_value)
        except ValueError:
            return None
        return value if 0.0 <= value <= 1.0 else None


@dataclass(frozen=True)
class QuestionSet:
    forecast_due_date: str
    name: str
    questions: tuple[Question, ...]

    def market(self) -> list[Question]:
        return [q for q in self.questions if q.is_market]

    def dataset(self) -> list[Question]:
        return [q for q in self.questions if not q.is_market]


def parse_question_set(payload: Any) -> QuestionSet:
    if not isinstance(payload, dict):
        raise FormatError("a question set is a JSON object")
    due, name, raw = payload.get("forecast_due_date"), payload.get("question_set"), payload.get("questions")
    if not isinstance(due, str) or not _ISO_DATE.match(due):
        raise FormatError("forecast_due_date must be an ISO date")
    if not isinstance(name, str) or not _SET_NAME.match(name):
        raise FormatError("question_set must be named like 2026-12-20-llm.json")
    if not isinstance(raw, list) or not raw:
        raise FormatError("questions must be a list with something in it")
    questions, seen = [], set()
    for number, item in enumerate(raw):
        if not isinstance(item, dict):
            raise FormatError(f"question {number} is not an object")
        missing = [f for f in REQUIRED_QUESTION_FIELDS if f not in item]
        if missing:
            raise FormatError(f"question {number} is missing {missing}")
        if not isinstance(item["id"], str):
            raise FormatError(f"question {number} has a combination id; those left the benchmark on 2025-10-26")
        dates = item["resolution_dates"]
        if dates == "N/A":
            dates = []
        elif (
            not isinstance(dates, list)
            or not dates
            or not all(isinstance(d, str) and _ISO_DATE.match(d) for d in dates)
        ):
            raise FormatError(f"question {number} has resolution_dates that are neither 'N/A' nor a list of dates")
        key = (item["source"], item["id"])
        if key in seen:
            raise FormatError(f"question {key} appears twice")
        seen.add(key)
        questions.append(
            Question(
                id=item["id"],
                source=item["source"],
                text=item["question"],
                resolution_criteria=item["resolution_criteria"],
                background=item.get("background", "N/A"),
                url=item["url"],
                freeze_value=str(item["freeze_datetime_value"]),
                freeze_explanation=item["freeze_datetime_value_explanation"],
                resolution_dates=tuple(dates),
                market_criteria=_given(item.get("market_info_resolution_criteria")),
                closes=day_of(item.get("market_info_close_datetime")),
            )
        )
    return QuestionSet(forecast_due_date=due, name=name, questions=tuple(questions))


def _given(value: object) -> str:
    """ForecastBench writes "N/A" where a question has nothing to say."""
    return value.strip() if isinstance(value, str) and value.strip() and value.strip() != "N/A" else ""


def criteria_for(question: Question) -> str:
    """How the question resolves, as the model is told: the set's wording, then the market's own where given."""
    parts = [question.resolution_criteria]
    if question.market_criteria:
        parts.append(f"The market's own resolution criteria: {question.market_criteria}")
    parts.append(f"Value when the set was frozen: {question.freeze_value} ({question.freeze_explanation})")
    return "\n".join(parts)


def load_question_set(path: str | Path) -> QuestionSet:
    text = Path(path).read_text(encoding="utf-8")
    try:
        return parse_question_set(json.loads(text))
    except json.JSONDecodeError as error:
        # latest-llm.json is a symlink in the datasets repository; fetched raw it holds only a file name.
        raise FormatError(f"{path} is not JSON. If it holds a file name, download that file instead.") from error


def render_question(question: Question, due: str, resolution_date: str | None = None) -> str:
    """Dataset questions are templates with {forecast_due_date} and {resolution_date}."""
    text = question.text.replace("{forecast_due_date}", due)
    return text.replace("{resolution_date}", resolution_date or "each of the dates listed below")


def _sources(
    question: Question,
    due: str,
    researcher: ResearchProvider,
    official: OfficialSeries | None,
    problems: list[str],
) -> list[Source]:
    """The publisher's own figures, where official.py knows them, then the research. Either is enough to go on.

    A read that fails is always written down. If the figures are there, a busy Wikipedia does not cost the question.
    """
    figures: list[Source] = []
    if official is not None:
        try:
            figures = official.about(question.source, question.id)
        except ResearchError as error:
            problems.append(f"{question.ledger_id}: the official figures were not read: {error}")
    try:
        return [*figures, *researcher.research(render_question(question, due))]
    except ResearchError as error:
        if not figures:
            raise
        problems.append(f"{question.ledger_id}: forecast from the official figures alone: {error}")
        return figures


def forecast_question_set(
    question_set: QuestionSet,
    *,
    model: ModelClient,
    researcher: ResearchProvider,
    ledger: Ledger,
    budget: RunBudget,
    dry_run: bool,
    run_id: str,
    today: date,
    clock: Callable[[], str] = utc_now,
    official: OfficialSeries | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Forecast each question once. Every forecast goes to the ledger before it goes into the returned list."""
    forecasts: list[dict[str, Any]] = []
    problems: list[str] = []
    due = question_set.forecast_due_date
    for question in question_set.questions:
        try:
            budget.start_question()
        except BudgetExceededError as error:
            problems.append(f"stopped at {question.ledger_id}: {error}")
            break
        try:
            sources = _sources(question, due, researcher, official, problems)
            prompt = binary_prompt(
                question=render_question(question, due),
                background="" if question.background == "N/A" else question.background,
                criteria=criteria_for(question),
                sources=sources,
                today=today,
                dates=None if question.is_market else list(question.resolution_dates),
                closes=question.closes,
            )
            reply = ask(model, budget, prompt, sources, question.ledger_id)
            if question.is_market:
                answers: dict[str | None, float] = {None: parse_probability(reply.text)}
            else:
                answers = dict(parse_dated_probabilities(reply.text, list(question.resolution_dates)))
            for resolution_date, probability in answers.items():
                ledger.append_forecast(
                    ForecastEntry(
                        platform=PLATFORM,
                        question_id=question.ledger_id,
                        resolution_date=resolution_date,
                        question_text_sha256=question_text_hash(render_question(question, due, resolution_date)),
                        probability=clip_probability(probability),
                        model=reply.model,  # the model the route says answered
                        sources=[source.for_ledger() for source in sources],
                        created_at=clock(),
                        method_version=config.METHOD_VERSION,
                        dry_run=dry_run,
                        run_id=run_id,
                        community_prediction=question.community_prediction(),
                        resolves_by=question.closes if question.is_market else None,
                    )
                )
                forecasts.append(
                    {
                        "id": question.id,
                        "source": question.source,
                        "forecast": clip_probability(probability),
                        "resolution_date": resolution_date,
                        "reasoning": None,
                    }
                )
        except BudgetExceededError as error:
            problems.append(f"stopped at {question.ledger_id}: {error}")
            break
        except Exception as error:  # noqa: BLE001 - one bad question must not end the round
            problems.append(f"{question.ledger_id}: {type(error).__name__}: {error}")
    return forecasts, problems


def coverage(question_set: QuestionSet, forecasts: list[dict[str, Any]]) -> dict[str, tuple[int, int]]:
    """(covered, requested) for market and dataset questions. A dataset question counts only with every date."""
    have = {(f["source"], f["id"], f["resolution_date"]) for f in forecasts}
    result = {}
    for label, questions in (("market", question_set.market()), ("dataset", question_set.dataset())):
        covered = sum(all((q.source, q.id, d) in have for d in q.requested()) for q in questions)
        result[label] = (covered, len(questions))
    return result


def check_round(existing_files: list[str], new_file: str) -> None:
    """A round takes at most three sets, and only one of them may carry the organisation's own name."""
    due = new_file.split(".")[0]
    same_round = [name for name in existing_files if name.startswith(f"{due}.") and name != new_file]
    if len(same_round) + 1 > config.FORECASTBENCH_MAX_SETS_PER_ROUND:
        raise FormatError(f"round {due} already has {len(same_round)} sets; a round takes at most three")
    named = [name for name in [*same_round, new_file] if ".anonymous-" not in name]
    if len(named) > 1:
        raise FormatError(f"round {due} would have {len(named)} sets under the organisation's name; only one may")


def build_forecast_set(
    question_set: QuestionSet,
    forecasts: list[dict[str, Any]],
    *,
    organization: str,
    model: str,
    model_organization: str,
    number: int,
    anonymous_number: int | None = None,
) -> tuple[str, dict[str, Any]]:
    """Returns (file name, forecast set). Refuses when either question type is under the required coverage.

    With anonymous_number, the set uses the anonymous name ForecastBench assigned, as its wiki section 6.1 says.
    That section also says the model field of an anonymous set "cannot refer to your organization name or to a
    model name submitted publicly". The first half is checked here when an organisation name is given; the
    second half cannot be checked from here and is the submitter's to keep.
    """
    if anonymous_number is not None:
        own_name = organization.strip().lower()
        if own_name and not own_name.startswith(("anonymous", "dry run")) and own_name in model.lower():
            raise FormatError("an anonymous set's model name must not contain the organisation's name")
        organization = model_organization = f"Anonymous {anonymous_number}"
        slug = f"anonymous-{anonymous_number}"
    else:
        slug = re.sub(r"[^a-z0-9]+", "-", organization.lower()).strip("-")
    for label, value in (("organization", organization), ("model", model), ("model_organization", model_organization)):
        if not value or not value.strip():
            raise FormatError(f"{label} is Krish's to choose and was not given")
    if not 1 <= number <= config.FORECASTBENCH_MAX_SETS_PER_ROUND:
        raise FormatError(
            f"a round takes at most {config.FORECASTBENCH_MAX_SETS_PER_ROUND} sets; number must be 1 to 3"
        )
    for label, (covered, requested) in coverage(question_set, forecasts).items():
        require_coverage(covered, requested, f"{label} question")
    forecast_set = {
        "organization": organization,
        "model": model,
        "model_organization": model_organization,
        "question_set": question_set.name,
        "forecasts": forecasts,
    }
    validate_forecast_set(forecast_set, question_set)
    return f"{question_set.forecast_due_date}.{slug}.{number}.json", forecast_set


def validate_forecast_set(forecast_set: Any, question_set: QuestionSet) -> None:
    """Checks a forecast set against the wiki's data dictionary and against the question set it answers."""
    if not isinstance(forecast_set, dict) or set(forecast_set) != FORECAST_SET_KEYS:
        raise FormatError(f"a forecast set has exactly the keys {sorted(FORECAST_SET_KEYS)}")
    for name in ("organization", "model", "model_organization"):
        if not isinstance(forecast_set[name], str) or not forecast_set[name].strip():
            raise FormatError(f"{name} must be a string with something in it")
    if forecast_set["question_set"] != question_set.name:
        raise FormatError(
            f"question_set is {forecast_set['question_set']!r}, the question set is {question_set.name!r}"
        )
    if not isinstance(forecast_set["forecasts"], list):
        raise FormatError("forecasts must be a list")
    wanted = {(q.source, q.id, d) for q in question_set.questions for d in q.requested()}
    seen = set()
    for number, forecast in enumerate(forecast_set["forecasts"]):
        if not isinstance(forecast, dict) or not {"id", "source", "forecast", "resolution_date"} <= set(forecast):
            raise FormatError(f"forecast {number} is missing id, source, forecast or resolution_date")
        if set(forecast) - FORECAST_KEYS:
            raise FormatError(f"forecast {number} has unknown keys {sorted(set(forecast) - FORECAST_KEYS)}")
        value = forecast["forecast"]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.0 <= value <= 1.0:
            raise FormatError(f"forecast {number} is not a number in [0, 1]")
        if not config.PROBABILITY_MIN <= value <= config.PROBABILITY_MAX:
            raise FormatError(f"forecast {number} is outside this bot's band")
        if forecast.get("reasoning") is not None and not isinstance(forecast["reasoning"], str):
            raise FormatError(f"forecast {number} has reasoning that is neither text nor null")
        key = (forecast["source"], forecast["id"], forecast["resolution_date"])
        if key not in wanted:
            raise FormatError(f"forecast {number} answers {key}, which the question set does not ask")
        if key in seen:
            raise FormatError(f"forecast {number} repeats {key}")
        seen.add(key)

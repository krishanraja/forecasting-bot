"""The Metaculus bot: a forecasting-tools ForecastBot that writes the ledger before it posts.

What is used from forecasting-tools 0.3.8: ForecastBot (the run loop, aggregation by median, the report and
its comment), MetaculusClient (reading questions, posting a prediction and a comment), BinaryQuestion,
ReasonedPrediction and MonetaryCostManager (so the report's price matches what was counted here).

What is not used, and why: GeneralLlm, structure_output, the research summariser and the built-in searchers
all call a provider through litellm and need a provider key. This repository holds none, so the model is
reached through model_client.ModelClient instead, and the labels in `_llm_config_defaults` are names only.

Binary questions only in this method. Other question types are skipped, never guessed.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from forecasting_tools import BinaryQuestion, ForecastBot, MetaculusQuestion, ReasonedPrediction
from forecasting_tools.ai_models.resource_managers.monetary_cost_manager import MonetaryCostManager
from forecasting_tools.data_models.forecast_report import ForecastReport

from . import config
from .forecaster import ParseError, ask, binary_prompt, day_of, parse_probability
from .guardrails import GuardrailError, NoSourcesError, RunBudget, clip_probability, require_sources
from .ledger import ForecastEntry, Ledger, question_text_hash, utc_now
from .model_client import ModelClient
from .research import ResearchProvider, Source, render

logger = logging.getLogger(__name__)
PLATFORM = "metaculus"
_STATUS_IN_MESSAGE = re.compile(r"Status code: (\d{3})")


class MetaculusError(Exception):
    """Metaculus refused or failed. Carries the status code and a fixed sentence, never the answer's body."""


def status_of(error: BaseException) -> str:
    """'HTTP 403' when the error carries a status code, else a fixed phrase. Nothing else is taken from it."""
    code = getattr(getattr(error, "response", None), "status_code", None)
    return f"HTTP {code}" if isinstance(code, int) and not isinstance(code, bool) else "no status code"


class _NoAnswerBodies(logging.Filter):
    """forecasting-tools logs the whole answer of a failed Metaculus request, and runner logs are public.

    Its line is replaced by the status code and a fixed sentence before any handler sees it.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if "Response text:" in message or "Response JSON:" in message:
            found = _STATUS_IN_MESSAGE.search(message)
            status = f"HTTP {found.group(1)}" if found else "an error"
            record.msg = f"Metaculus answered {status}. The body of its answer is not printed."
            record.args = ()
        return True


# The logger forecasting-tools' raise_for_status_with_additional_info writes to.
logging.getLogger("forecasting_tools.util.misc").addFilter(_NoAnswerBodies())


def question_key(question: MetaculusQuestion) -> str:
    if question.id_of_question is None:
        raise GuardrailError("a question with no id cannot be recorded, so it is not forecast")
    return str(question.id_of_question)


class LedgerFirstBot(ForecastBot):
    def __init__(
        self,
        *,
        model: ModelClient,
        researcher: ResearchProvider,
        ledger: Ledger,
        budget: RunBudget,
        submit: bool,
        run_id: str,
        predictions_per_research_report: int = 1,
        metaculus_client: Any = None,
        clock: Callable[[], str] = utc_now,
        reports_dir: str | Path | None = None,
    ) -> None:
        if submit and model.is_fixture:
            raise GuardrailError("a fixture model's forecasts are never submitted")
        super().__init__(
            research_reports_per_question=1,
            predictions_per_research_report=predictions_per_research_report,
            use_research_summary_to_forecast=False,
            publish_reports_to_metaculus=False,  # the parent never posts; this class posts after the ledger write
            folder_to_save_reports_to=None,
            skip_previously_forecasted_questions=submit,
            enable_summarize_research=False,
            extra_metadata_in_explanation=False,
            metaculus_client=metaculus_client,
        )
        self._model = model
        self._researcher = researcher
        self._ledger = ledger
        self._budget = budget
        self._submit = submit
        self._run_id = run_id
        self._clock = clock
        self._reports_dir = Path(reports_dir) if reports_dir else None
        self._sources: dict[str, list[Source]] = {}
        self._answered_by: dict[str, list[str]] = {}
        self.warnings: list[str] = []
        self.no_source: list[str] = []
        self.skipped: list[str] = []

    @property
    def ledger_path(self) -> Path:
        return self._ledger.path

    def ledger_head(self) -> str:
        return self._ledger.head()

    @classmethod
    def _llm_config_defaults(cls) -> dict[str, Any]:
        # Labels for the report only. Nothing here is passed to litellm, so no provider key is read or needed.
        return {"default": "model-client", "summarizer": None, "researcher": "public-sources", "parser": None}

    async def forecast_questions(
        self, questions: Sequence[MetaculusQuestion], return_exceptions: bool = False
    ) -> list[ForecastReport] | list[ForecastReport | BaseException]:
        chosen: list[MetaculusQuestion] = []
        for question in questions:
            if not isinstance(question, BinaryQuestion):
                self.skipped.append(f"{question.page_url}: not a binary question")
            elif self._ledger.is_posted((PLATFORM, question_key(question), None)):
                self.skipped.append(f"{question.page_url}: already posted, never rewritten")
            elif len(chosen) >= self._budget.max_questions:
                self.skipped.append(f"{question.page_url}: over the cap of {self._budget.max_questions} questions")
            else:
                chosen.append(question)
        for line in self.skipped:
            logger.info("Skipped %s", line)
        return await super().forecast_questions(chosen, return_exceptions)

    async def run_research(self, question: MetaculusQuestion) -> str:
        sources = await asyncio.to_thread(self._researcher.research, question.question_text)
        try:
            require_sources(sources, question_key(question))
        except NoSourcesError:
            # The guardrail working as designed, not a fault: counted apart so a run can say which is which.
            self.no_source.append(question.page_url)
            raise
        self._sources[question_key(question)] = sources
        return render(sources)

    async def _run_forecast_on_binary(self, question: BinaryQuestion, research: str) -> ReasonedPrediction[float]:
        sources = self._sources.get(question_key(question), [])
        prompt = binary_prompt(
            question=question.question_text,
            background=question.background_info or "",
            criteria="\n".join(part for part in (question.resolution_criteria, question.fine_print) if part),
            sources=sources,
            today=datetime.now(UTC).date(),
            closes=day_of(question.close_time),
            resolves=day_of(question.scheduled_resolution_time),
        )
        reply = ask(self._model, self._budget, prompt, sources, question_key(question))
        MonetaryCostManager.increase_current_usage_in_parent_managers(
            config.ASSUMED_COST_PER_CALL_USD if reply.cost_usd is None else reply.cost_usd
        )
        self._answered_by.setdefault(question_key(question), []).append(reply.model)
        try:
            probability = parse_probability(reply.text)
        except ParseError:
            self._keep_unread(question_key(question), reply.text)
            raise
        return ReasonedPrediction(prediction_value=probability, reasoning=reply.text)

    def _keep_unread(self, key: str, text: str) -> None:
        """A reply with no readable answer goes in the run's artifact, never the log, so a person can see why."""
        if self._reports_dir:
            folder = self._reports_dir / "unread"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{key}.md").write_text(text, encoding="utf-8")

    async def _run_forecast_on_multiple_choice(self, question: Any, research: str) -> Any:
        raise NotImplementedError("this method forecasts binary questions only")

    async def _run_forecast_on_numeric(self, question: Any, research: str) -> Any:
        raise NotImplementedError("this method forecasts binary questions only")

    async def _run_individual_question(self, question: MetaculusQuestion) -> ForecastReport:
        self._budget.start_question()
        key = question_key(question)
        report = await super()._run_individual_question(question)  # research, model, median; posts nothing
        sources = self._sources.get(key, [])
        require_sources(sources, key)
        report.prediction = clip_probability(report.prediction)
        community = getattr(question, "community_prediction_at_access_time", None)
        record = self._ledger.append_forecast(
            ForecastEntry(
                platform=PLATFORM,
                question_id=key,
                question_text_sha256=question_text_hash(question.question_text),
                probability=report.prediction,
                # The model the route says answered, not the one asked for. They can differ.
                model="+".join(sorted(set(self._answered_by.get(key, [])))) or self._model.model_name,
                sources=[source.for_ledger() for source in sources],
                created_at=self._clock(),
                method_version=config.METHOD_VERSION,
                dry_run=not self._submit,
                run_id=self._run_id,
                community_prediction=community,
                resolves_by=day_of(question.scheduled_resolution_time) or day_of(question.close_time),
            )
        )
        if self._reports_dir:
            # What would be posted as the comment, kept so a person can read it before any real run.
            self._reports_dir.mkdir(parents=True, exist_ok=True)
            (self._reports_dir / f"{key}.md").write_text(report.explanation, encoding="utf-8")
        if self._submit:
            self._post(question, report, record["entry_id"])
        return report

    def _post(self, question: MetaculusQuestion, report: ForecastReport, entry_id: str) -> None:
        """Post the prediction, record it as posted at once, then post the comment.

        forecasting-tools' own publish_report_to_metaculus does both posts in one call. If the comment failed
        there, the forecast would be live with no posted line, and the next run would skip the question as
        already forecast, so it would never be scored. So the two posts are made here, and the posted line
        is written between them. A comment that fails is a warning: the forecast is public and recorded.
        """
        if question.id_of_question is None or question.id_of_post is None:
            raise GuardrailError("posting needs the question id and the post id; nothing was posted")
        client = self.metaculus_client
        try:
            client.post_binary_question_prediction(question.id_of_question, report.prediction)
        except Exception as error:  # noqa: BLE001 - whatever it is, its text may repeat Metaculus's answer
            # `from None`: the original error's text holds the answer's body, and a traceback would print it.
            raise MetaculusError(
                f"Metaculus did not take the forecast ({status_of(error)}). Nothing was posted for this question. "
                "The body of its answer is not printed"
            ) from None
        self._ledger.append_posted(entry_id, posted_at=self._clock(), via="metaculus-api")
        try:
            client.post_question_comment(question.id_of_post, report.explanation)
        except Exception as error:  # noqa: BLE001 - the forecast is posted and recorded; say so and go on
            line = f"{question.page_url}: forecast posted and recorded, comment failed ({status_of(error)})"
            self.warnings.append(line)
            logger.warning("%s", line)

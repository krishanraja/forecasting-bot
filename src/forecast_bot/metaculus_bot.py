"""The Metaculus bot: a forecasting-tools ForecastBot that writes the ledger before it posts.

What is used from forecasting-tools 0.3.8: ForecastBot (the run loop, aggregation by median, the report and
its comment), MetaculusClient (reading questions, posting a prediction and a comment), BinaryQuestion,
ReasonedPrediction and MonetaryCostManager (so the report's price matches what was counted here).

What is not used, and why: GeneralLlm, structure_output, the research summariser and the built-in searchers
all call a provider through litellm and need a provider key. This repository holds none, so the model is
reached through model_client.ModelClient instead, and the labels in `_llm_config_defaults` are names only.

Binary questions only in method-v1. Other question types are skipped, never guessed.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from forecasting_tools import BinaryQuestion, ForecastBot, MetaculusQuestion, ReasonedPrediction
from forecasting_tools.ai_models.resource_managers.monetary_cost_manager import MonetaryCostManager
from forecasting_tools.data_models.forecast_report import ForecastReport

from . import config
from .forecaster import ask, binary_prompt, parse_probability
from .guardrails import GuardrailError, RunBudget, clip_probability, require_sources
from .ledger import ForecastEntry, Ledger, question_text_hash, utc_now
from .model_client import ModelClient
from .research import ResearchProvider, Source, render

logger = logging.getLogger(__name__)
PLATFORM = "metaculus"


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
        self.skipped: list[str] = []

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
        require_sources(sources, question_key(question))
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
        )
        reply = ask(self._model, self._budget, prompt, sources, question_key(question))
        MonetaryCostManager.increase_current_usage_in_parent_managers(
            config.ASSUMED_COST_PER_CALL_USD if reply.cost_usd is None else reply.cost_usd
        )
        return ReasonedPrediction(prediction_value=parse_probability(reply.text), reasoning=reply.text)

    async def _run_forecast_on_multiple_choice(self, question: Any, research: str) -> Any:
        raise NotImplementedError("method-v1 forecasts binary questions only")

    async def _run_forecast_on_numeric(self, question: Any, research: str) -> Any:
        raise NotImplementedError("method-v1 forecasts binary questions only")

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
                model=self._model.model_name,
                sources=[source.for_ledger() for source in sources],
                created_at=self._clock(),
                method_version=config.METHOD_VERSION,
                dry_run=not self._submit,
                run_id=self._run_id,
                community_prediction=community,
            )
        )
        if self._reports_dir:
            # What would be posted as the comment, kept so a person can read it before any real run.
            self._reports_dir.mkdir(parents=True, exist_ok=True)
            (self._reports_dir / f"{key}.md").write_text(report.explanation, encoding="utf-8")
        if self._submit:
            await report.publish_report_to_metaculus(metaculus_client=self.metaculus_client)
            self._ledger.append_posted(record["entry_id"], posted_at=self._clock(), via="metaculus-api")
        return report

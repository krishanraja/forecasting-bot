"""Research with a plan: the model names what to look up, then Wikipedia and recent news are read for it.

Pasting a whole question into a search box finds pages that share its words. On 27 December 2026 a question on
the 2028 US election was answered from pages on a California governor's race and a New York mayor's race.
"""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime

from .forecaster import call_model
from .guardrails import RunBudget
from .model_client import ModelClient, ModelError
from .news import CurrentEvents
from .research import ResearchError, Source, WikipediaResearch, meaning_words

logger = logging.getLogger(__name__)
MAX_SEARCHES = 3
PAGES_PER_SEARCH = 2
EXCERPT_CHARS = 1200
_SEARCH = re.compile(r"^[\s*_`>#\-\d.)]*SEARCH[\s*_`]*:[\s*_`\"]*(.+?)[\s*_`\"]*$", re.MULTILINE)


def plan_prompt(question: str, today: date) -> str:
    return (
        "You are preparing to forecast this question and may look things up in an encyclopedia first.\n\n"
        f"Question:\n{question}\n\n"
        f"Today is {today.isoformat()}. Your own memory stops well before that.\n\n"
        f"Name up to {MAX_SEARCHES} searches, each two to six words, like the title of an encyclopedia article. "
        "Choose what a forecaster most needs: the exact subject, then how often this kind of thing has happened "
        "before, then who or what holds the position now if the question turns on an office, a champion or a "
        "record. Do not repeat the question.\n\n"
        'Answer with one line for each search and nothing else, in this form:\nSEARCH: words to look up'
    )


def parse_searches(text: str) -> list[str]:
    kept: list[str] = []
    for found in _SEARCH.findall(text):
        search = " ".join(found.split())[:100]
        if search and search.lower() not in (known.lower() for known in kept):
            kept.append(search)
    return kept[:MAX_SEARCHES]


class PlannedResearch:
    name = "planned"

    def __init__(
        self,
        model: ModelClient,
        budget: RunBudget,
        wikipedia: WikipediaResearch | None = None,
        news: CurrentEvents | None = None,
        today: Callable[[], date] = lambda: datetime.now(UTC).date(),
    ) -> None:
        self._model, self._budget, self._today = model, budget, today
        self._wikipedia = wikipedia or WikipediaResearch(limit=PAGES_PER_SEARCH, excerpt_chars=EXCERPT_CHARS)
        self._news = news or CurrentEvents()
        self._news_lock = threading.Lock()
        self._news_down = False

    def _searches(self, question_text: str) -> list[str]:
        try:
            reply = call_model(self._model, self._budget, plan_prompt(question_text, self._today()))
        except ModelError as error:
            logger.warning("No search plan (%s); the question's own words are searched instead", error)
            return []
        return parse_searches(reply.text)

    def research(self, question_text: str) -> list[Source]:
        """The planned searches, then the news. With no usable plan, or nothing found, the question's own words."""
        searches = self._searches(question_text)
        found: dict[str, Source] = {}
        for search in searches:
            try:
                for source in self._wikipedia.search(search):
                    found.setdefault(source.url, source)
            except ResearchError as error:
                # One busy answer must not cost the searches that worked. If none did, the read below decides.
                logger.warning("One planned search was not read: %s", error)
        if not found:
            found = {source.url: source for source in self._wikipedia.research(question_text)}
        return [*found.values(), *self._recent(meaning_words(" ".join([question_text, *searches])))]

    def _recent(self, words: set[str]) -> list[Source]:
        """News helps and is never required: when it cannot be read, the run says so once and goes on."""
        with self._news_lock:
            if self._news_down:
                return []
            try:
                return self._news.about(words)
            except ResearchError as error:
                self._news_down = True
                logger.warning("Recent news was not read this run: %s", error)
                return []

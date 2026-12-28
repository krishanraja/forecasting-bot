"""Recent news, from Wikipedia's daily "Current events" pages.

Volunteers write one page a day, and each item cites the outlet it came from. The pages are on a host research
may already read, are free to reuse (CC BY-SA), and were current to the day before when checked on 2026-12-27.
They carry the world's larger stories, not everything: a question about a small matter will often match nothing.
Two others were tried that day and left out: Google News's feed forbids this kind of use in its own terms, and
GDELT answered HTTP 429 to a single request from a shared address, which is what a GitHub runner has.
"""

from __future__ import annotations

import math
import re
import urllib.parse
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from .research import Fetch, ResearchError, Source, fetch_public, meaning_words, mediawiki_query, now_iso

DAYS = 14
MAX_ITEMS = 6
_MONTHS = "January February March April May June July August September October November December".split()
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_CITATION = re.compile(r"\[https?://[^\]\s]+(?:\s[^\]]*)?\]")
_TEMPLATE = re.compile(r"\{\{[^{}]*\}\}")
_LINK = re.compile(r"\[\[(?:[^\]|]*\|)?([^\]|]+)\]\]")


@dataclass(frozen=True)
class NewsItem:
    day: date
    text: str


def page_title(day: date) -> str:
    return f"Portal:Current events/{day.year} {_MONTHS[day.month - 1]} {day.day}"


def page_url(day: date) -> str:
    return "https://en.wikipedia.org/wiki/" + urllib.parse.quote(page_title(day).replace(" ", "_"), safe=":/")


def plain(wikitext: str) -> str:
    text = _TEMPLATE.sub("", _CITATION.sub("", wikitext))
    text = _LINK.sub(r"\1", text).replace("'''", "").replace("''", "")
    return " ".join(text.split())


def items_of(day: date, wikitext: str) -> list[NewsItem]:
    """Each cited line, with the headings above it, so "Two people are killed" still says where."""
    found: list[NewsItem] = []
    headings: dict[int, str] = {}
    for line in _COMMENT.sub("", wikitext).splitlines():
        stars = re.match(r"^(\*+)\s*(.*)$", line.strip())
        if not stars:
            continue
        depth, body = len(stars.group(1)), stars.group(2)
        headings = {level: text for level, text in headings.items() if level < depth}
        if _CITATION.search(body):
            above = [headings[level] for level in sorted(headings) if headings[level]]
            found.append(NewsItem(day, ": ".join([*above, plain(body)])))
        else:
            headings[depth] = plain(body)
    return found


def matching(items: list[NewsItem], words: set[str], limit: int = MAX_ITEMS) -> list[NewsItem]:
    """The items that share at least two RARE words, rarer words counting for more. Newest first on a tie.

    Rare is in no more than one item in twenty (or three, on a short list). "United", "States" and "president"
    are in so many items that sharing them says nothing: on the first live try they brought in six stories
    that had no bearing on the question.
    """
    bags = [meaning_words(item.text) for item in items]
    seen = Counter(word for bag in bags for word in bag)
    common_above = max(3, len(items) / 20)
    scored = []
    for item, bag in zip(items, bags, strict=True):
        shared = {word for word in bag & words if seen[word] <= common_above}
        if len(shared) >= 2:
            scored.append((sum(math.log(1 + len(items) / seen[word]) for word in shared), item.day, item))
    scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return [item for _, _, item in scored[:limit]]


class CurrentEvents:
    """Reads the last days once per run, in one request, and picks from them for each question."""

    def __init__(
        self,
        fetch: Fetch = fetch_public,
        clock: Callable[[], str] = now_iso,
        today: Callable[[], date] = lambda: datetime.now(UTC).date(),
        days: int = DAYS,
    ) -> None:
        self._fetch, self._clock, self._today, self._days = fetch, clock, today, days
        self._items: list[NewsItem] | None = None
        self._read_at = ""

    def url(self) -> str:
        days = [self._today() - timedelta(days=back) for back in range(self._days)]
        params = {
            "action": "query",
            "prop": "revisions",
            "rvprop": "content",
            "rvslots": "main",
            "titles": "|".join(page_title(day) for day in days),
            "format": "json",
            "formatversion": "2",
        }
        return "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(params)

    def items(self) -> list[NewsItem]:
        """Every item of the last days. None at all, over two weeks, is a failed read and never "no news".

        A busy answer has already been waited out and asked again by the time `fetch` gives up.
        """
        if self._items is None:
            query = mediawiki_query(self._fetch(self.url()), "Wikipedia's news pages")
            by_title = {page_title(self._today() - timedelta(days=b)): b for b in range(self._days)}
            items: list[NewsItem] = []
            for page in query.get("pages") or []:
                back = by_title.get(page.get("title", ""))
                revisions = page.get("revisions") or []
                if back is None or not revisions:
                    continue  # today's page may not have been started
                text = ((revisions[0].get("slots") or {}).get("main") or {}).get("content", "")
                items += items_of(self._today() - timedelta(days=back), text)
            if not items:
                raise ResearchError("Wikipedia's news pages held no items this code could read")
            self._items, self._read_at = items, self._clock()
        return self._items

    def about(self, words: set[str]) -> list[Source]:
        """One source for each day that has a matching item, newest day first."""
        chosen = matching(self.items(), words)
        sources = []
        for day in sorted({item.day for item in chosen}, reverse=True):
            lines = " / ".join(item.text for item in chosen if item.day == day)
            sources.append(Source(page_url(day), f"News of {day.isoformat()}", self._read_at, lines))
        return sources

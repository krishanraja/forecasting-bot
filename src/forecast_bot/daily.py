"""`forecast-bot read-daily`: read the public sources once and say how many answered. It does nothing else.

Krish allowed a daily reading on 2026-12-28, and only a reading: it makes no forecast, calls no model, posts nothing
and never opens the ledger. That is held by what this file can reach. It loads the research code and the list of
crowd questions, and none of the code that forecasts, spends, posts or writes the ledger (tests/test_daily.py).

Each read is one of four things. "read": the source answered with something usable. "empty": it answered properly
and had nothing. "refused": it did not answer, or answered with something that is not data. "stale": it answered,
and its newest entry is too old. Only the first counts as read.
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from functools import partial
from pathlib import Path

from . import crowd, official
from .news import CurrentEvents
from .research import EmptyAnswerError, Fetch, ResearchError, Source, WikipediaResearch, fetch_public

MIN_SHARE_READ = 0.90
SEARCHES = 10  # Wikipedia is slow to a shared address: 20 took over eight minutes on 2026-12-28
MAX_SECONDS = 600  # for the articles, and again for the figures; the workflow is stopped at 40 minutes
ARTICLES_PAUSE_SECONDS = 10.0  # five times a forecast's pause: nothing waits for this, and Wikipedia is short of room
GIVE_UP_AFTER = 3  # refusals in a row from one host. Asking a busy host again and again helps nobody.
SET_STALE_AFTER_DAYS = 16  # a new set is due every 14 days
NEWS_STALE_AFTER_DAYS = 2
FIGURES_STALE_AFTER_DAYS = 10  # longer than any run of bank holidays

SET, PRICES, NEWS = "ForecastBench question set", "Polymarket live prices", "Wikipedia news pages"
ARTICLES = "Wikipedia articles"
GROUPS = (SET, PRICES, NEWS, ARTICLES, official.ECB, official.NY_FED)
STATUSES = ("read", "empty", "refused", "stale")


@dataclass(frozen=True)
class Read:
    group: str
    name: str
    status: str
    detail: str


@dataclass
class Reading:
    started_at: str
    question_set: str = ""
    questions_in_set: int = 0
    open_questions: list[crowd.CrowdQuestion] = field(default_factory=list)
    reads: list[Read] = field(default_factory=list)
    sources: list[Source] = field(default_factory=list)

    def count(self, status: str, group: str | None = None) -> int:
        return sum(1 for r in self.reads if r.status == status and group in (None, r.group))

    def problems(self) -> list[str]:
        """Why this reading is not good enough. An empty list is a pass."""
        found = []
        if not self.questions_in_set:
            found.append("no questions were read")
        elif not self.open_questions:
            found.append("no open question with a live price was read")
        read = self.count("read")
        if not self.reads or read < MIN_SHARE_READ * len(self.reads):
            found.append(f"{read} of {len(self.reads)} expected sources were read, under {MIN_SHARE_READ:.0%}")
        for group in GROUPS:  # one host down can hide inside the total when another host has many more reads
            if any(r.group == group for r in self.reads) and not self.count("read", group):
                found.append(f"nothing was read from: {group}")
        return found


def _attempt(reading: Reading, group: str, name: str, run: Callable[[], tuple[str, str]]) -> bool:
    """Do one read and write down how it went. True unless it was refused."""
    try:
        status, detail = run()
    except EmptyAnswerError as error:
        status, detail = "empty", str(error)
    except ResearchError as error:
        status, detail = "refused", str(error)
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        # Only the kind of error: its text could repeat what the host sent, and this log is public.
        status, detail = "refused", f"the answer is in a shape this code does not know ({type(error).__name__})"
    reading.reads.append(Read(group, name, status, detail))
    return status != "refused"


def _each(
    reading: Reading,
    group: str,
    jobs: Iterator[tuple[str, Callable[[], tuple[str, str]]]],
    out_of_time: Callable[[], bool] = lambda: False,
    give_up_after: int = GIVE_UP_AFTER,
) -> None:
    refused = 0
    for name, run in jobs:
        if out_of_time():
            reading.reads.append(Read(group, name, "refused", "not asked, because the earlier reads took too long"))
            continue
        if refused == give_up_after:
            reading.reads.append(Read(group, name, "refused", f"not asked, after {refused} refusals in a row"))
            continue
        refused = 0 if _attempt(reading, group, name, run) else refused + 1


def one_retry(url: str) -> bytes:
    return fetch_public(url, tries=2)


def read_all(
    *,
    crowd_read: Callable[[str], bytes] = crowd.fetch,
    fetch: Fetch = one_retry,
    figures_fetch: Fetch | None = None,
    pause: Callable[[float], None] | None = None,
    now: datetime | None = None,
    seconds: Callable[[], float] = time.monotonic,
) -> Reading:
    now = now or datetime.now(UTC)
    today = now.date()
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    reading = Reading(started_at=stamp)
    wait = pause or time.sleep
    clock = {"clock": lambda: stamp}
    given: list[dict] = []
    pool: list[dict] = []

    def the_set() -> tuple[str, str]:
        name = crowd.latest_set_name(crowd_read)
        payload = crowd.read_set(name, crowd_read)
        pool.extend(crowd.candidates(payload, now))
        given.extend(payload["questions"])
        reading.question_set, reading.questions_in_set = name, len(given)
        if not given:
            raise EmptyAnswerError("the question set holds no questions")
        age = (today - date.fromisoformat(name[:10])).days
        return ("stale" if age > SET_STALE_AFTER_DAYS else "read"), f"{len(given)} questions, due {name[:10]}"

    _attempt(reading, SET, "the newest set", the_set)

    def the_news() -> tuple[str, str]:
        items = CurrentEvents(fetch=fetch, today=lambda: today, **clock).items()
        newest = max(item.day for item in items)
        old = newest < today - timedelta(days=NEWS_STALE_AFTER_DAYS)
        return ("stale" if old else "read"), f"{len(items)} items, newest {newest.isoformat()}"

    _attempt(reading, NEWS, "the last 14 days", the_news)

    if not given:  # what the rest should have held is unknown, and unknown is not nothing
        for group in (PRICES, ARTICLES, official.ECB, official.NY_FED):
            reading.reads.append(Read(group, "all of it", "refused", "not asked: the question set was not read"))
        return reading

    prices: dict[str, float] = {}

    def the_prices(batch: list[dict]) -> tuple[str, str]:
        found = crowd.live_prices(batch, crowd_read)
        prices.update(found)
        return "read", f"{len(found)} of {len(batch)} open, and traded enough to mean something"

    batches = crowd.batches(pool)
    jobs = ((f"request {n} of {len(batches)}", partial(the_prices, batch)) for n, batch in enumerate(batches, 1))
    _each(reading, PRICES, jobs)
    reading.open_questions = crowd.choose(pool, prices, len(pool))

    wikipedia = WikipediaResearch(fetch=fetch, **clock, pause=lambda _: wait(ARTICLES_PAUSE_SECONDS))

    def the_articles(question: crowd.CrowdQuestion) -> tuple[str, str]:
        found = wikipedia.research(question.text)
        if not found:
            raise EmptyAnswerError("Wikipedia answered and has no article for this question")
        reading.sources.extend(found)
        return "read", f"{len(found)} articles"

    articles_end = seconds() + MAX_SECONDS
    jobs = ((question.url, partial(the_articles, question)) for question in reading.open_questions[:SEARCHES])
    _each(reading, ARTICLES, jobs, out_of_time=lambda: seconds() > articles_end)

    fetched_by = {} if figures_fetch is None else {"fetch": figures_fetch}
    figures = official.OfficialSeries(**fetched_by, **clock, pause=wait)

    def the_figures(series: official.Series) -> tuple[str, str]:
        found = figures.read(series)
        reading.sources.append(found.source)
        old = found.newest < today - timedelta(days=FIGURES_STALE_AFTER_DAYS)
        return ("stale" if old else "read"), f"newest {found.newest.isoformat()}"

    asked = [(item["id"], official.series_for(item["source"], str(item["id"]))) for item in given]
    wanted = [(name, series) for name, series in asked if series is not None]
    figures.plan([series for _, series in wanted])
    figures_end = seconds() + MAX_SECONDS
    for publisher in (official.ECB, official.NY_FED):
        jobs = ((name, partial(the_figures, one)) for name, one in wanted if one.publisher == publisher)
        # Several series share an address, and a failed address is never asked twice, so three misses can be one read.
        _each(reading, publisher, jobs, out_of_time=lambda: seconds() > figures_end, give_up_after=len(wanted))
    return reading


def summary(reading: Reading) -> str:
    """The reading in plain words, as Markdown. Every read that did not work is named."""
    problems = reading.problems()
    lines = [
        f"# Daily reading, {reading.started_at[:10]}: {'NOT GOOD ENOUGH' if problems else 'good'}",
        "",
        *[f"- **{problem[0].upper()}{problem[1:]}.**" for problem in problems],
        f"- Question set {reading.question_set or 'not read'}: {reading.questions_in_set} questions, of which "
        f"{len(reading.open_questions)} are different Polymarket questions with a live price.",
        "- No forecast was made, no model was called and nothing was posted.",
        "",
        "| Source | Expected | Read | Empty | Refused | Stale |",
        "|---|---|---|---|---|---|",
    ]
    for group in GROUPS:
        counts = [reading.count(status, group) for status in STATUSES]
        lines.append(f"| {group} | {sum(counts)} | " + " | ".join(str(count) for count in counts) + " |")
    totals = [len(reading.reads), *[reading.count(status) for status in STATUSES]]
    lines += ["| **All** | " + " | ".join(str(total) for total in totals) + " |", ""]
    missed = [r for r in reading.reads if r.status != "read"]
    if missed:
        lines += ["## Not read", "", *[f"- {r.group}, {r.name}: {r.status}. {r.detail}." for r in missed], ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None, *, read: Callable[[], Reading] = read_all) -> int:
    parser = argparse.ArgumentParser(prog="forecast-bot read-daily", description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--out-dir", default="out/read-daily")
    out = Path(parser.parse_args(argv).out_dir)
    reading = read()
    text = summary(reading)
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.md").write_text(text, encoding="utf-8")
    record = {**asdict(reading), "problems": reading.problems()}
    (out / "reading.json").write_text(json.dumps(record, indent=1, default=str) + "\n", encoding="utf-8")
    print(text)
    return 1 if reading.problems() else 0

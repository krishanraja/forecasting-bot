"""Questions with a live, public crowd forecast, for `forecast-bot compare` and nothing else.

ForecastBench's published question sets say which questions (a research group vets them), and Polymarket's public
API says what its real-money market gives each one now. Both were read live on 2026-12-27, with no key. The price
in the question set itself is about 10 days old when published, so it is never used: one had moved from 23% to 1%.

Two others were tried that day. Metaculus gives a bot account no crowd number outside its testing area (run
52113312313 found 0 questions of 25). Manifold's play-money list held "P vs NP will be resolved" at 63%.

This is for choosing and marking questions. Neither host is a research source, and the crowd's number never
reaches the model.
"""

from __future__ import annotations

import json
import random
import re
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from . import compare
from .research import EmptyAnswerError, Opener, ResearchError, _open, json_body, meaning_words, read_with_retry

SETS_HOST = "raw.githubusercontent.com"
PRICES_HOST = "gamma-api.polymarket.com"
SETS = "https://raw.githubusercontent.com/forecastingresearch/forecastbench-datasets/main/datasets/question_sets/"
LATEST = "latest-llm.json"  # holds only the newest set's file name
PRICES_PER_REQUEST = 20
_SET_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}-llm\.json$")


@dataclass(frozen=True)
class CrowdQuestion:
    url: str
    text: str
    criteria: str
    closes: datetime
    crowd: float


def fetch(url: str, *, opener: Opener = _open, sleep: Callable[[float], None] = time.sleep) -> bytes:
    """One read, and one more after the wait the host asks for when it answers 429 or 503."""
    parts = urllib.parse.urlsplit(url)
    allowed = parts.hostname == PRICES_HOST or url.startswith(SETS)
    if parts.scheme != "https" or not allowed:
        raise ResearchError(f"refused: the crowd's questions are read only from ForecastBench and {PRICES_HOST}")
    return read_with_retry(url, 30.0, opener=opener, sleep=sleep, tries=2)


def latest_set_name(read: Callable[[str], bytes] = fetch) -> str:
    name = read(SETS + LATEST).decode("utf-8", errors="replace").strip()
    if not _SET_NAME.match(name):
        raise ResearchError(f"{SETS_HOST} did not name the newest question set")
    return name


def read_set(name: str, read: Callable[[str], bytes] = fetch) -> object:
    return json_body(read(SETS + name), SETS_HOST)


def _alike(one: set[str], other: set[str]) -> bool:
    """Six in ten of the shorter question's words: ten versions of one event would count its answer ten times."""
    return bool(one and other) and len(one & other) >= 0.6 * min(len(one), len(other))


def live_price(market: dict) -> float | None:
    """The market's chance of Yes. None unless it is open, a plain Yes or No, and traded enough to mean something."""
    if market.get("closed") is not False or float(market.get("volumeNum") or 0) < compare.MIN_VOLUME_USD:
        return None
    try:
        names, prices = json.loads(market["outcomes"]), json.loads(market["outcomePrices"])
        chance = float(prices[names.index("Yes")])
    except (KeyError, TypeError, ValueError, IndexError):
        return None
    return chance if 0.0 <= chance <= 1.0 else None


def candidates(question_set: object, now: datetime) -> list[dict]:
    """Polymarket questions closing in two weeks to a year, in an order fixed by a seed and not by anyone's eye."""
    if not isinstance(question_set, dict) or not isinstance(question_set.get("questions"), list):
        raise ResearchError("the question set is in a shape this code does not know")
    kept = []
    for item in question_set["questions"]:
        if item.get("source") != "polymarket":
            continue
        try:
            closes = datetime.fromisoformat(item["market_info_close_datetime"])
        except (KeyError, TypeError, ValueError):
            continue
        soonest, latest = compare.RESOLVES_AFTER_DAYS, compare.RESOLVES_WITHIN_DAYS
        if now + timedelta(days=soonest) <= closes <= now + timedelta(days=latest):
            kept.append(item)
    random.Random(compare.SEED).shuffle(kept)
    return kept


def batches(pool: list[dict]) -> list[list[dict]]:
    return [pool[start : start + PRICES_PER_REQUEST] for start in range(0, len(pool), PRICES_PER_REQUEST)]


def live_prices(batch: list[dict], read: Callable[[str], bytes] = fetch) -> dict[str, float]:
    """One request's prices. An answer that is not a list of markets is an error, never "no market has a price"."""
    ids = [("condition_ids", str(item["id"])) for item in batch]
    found = json_body(read(f"https://{PRICES_HOST}/markets?{urllib.parse.urlencode(ids)}"), PRICES_HOST)
    if not isinstance(found, list) or not all(isinstance(market, dict) and "conditionId" in market for market in found):
        raise ResearchError(f"{PRICES_HOST} answered in a shape this code does not know")
    if not found:
        raise EmptyAnswerError(f"{PRICES_HOST} knew none of the {len(batch)} markets asked for")
    priced = {market["conditionId"]: live_price(market) for market in found}
    return {market: price for market, price in priced.items() if price is not None}


def questions(
    count: int, question_set: str, *, read: Callable[[str], bytes] = fetch, now: datetime | None = None
) -> list[CrowdQuestion]:
    pool = candidates(read_set(question_set, read), now or datetime.now(UTC))
    prices: dict[str, float] = {}
    empty: list[EmptyAnswerError] = []
    for batch in batches(pool):
        try:
            prices |= live_prices(batch, read)
        except EmptyAnswerError as error:  # the last few may all have closed; every one of them has not
            empty.append(error)
    if empty and len(empty) == len(batches(pool)):
        raise empty[0]
    return choose(pool, prices, count)


def choose(pool: list[dict], prices: dict[str, float], count: int) -> list[CrowdQuestion]:
    """The first questions with a live price, leaving out any that is nearly the same as one already chosen."""
    given: list[CrowdQuestion] = []
    words: list[set[str]] = []
    for item in pool:
        bag = meaning_words(item["question"])
        if item["id"] not in prices or any(_alike(bag, other) for other in words):
            continue
        words.append(bag)
        given.append(
            CrowdQuestion(
                url=item["url"],
                text=item["question"],
                criteria=str(item.get("market_info_resolution_criteria") or item.get("background") or "")[:2500],
                closes=datetime.fromisoformat(item["market_info_close_datetime"]),
                crowd=prices[item["id"]],
            )
        )
        if len(given) == count:
            break
    return given

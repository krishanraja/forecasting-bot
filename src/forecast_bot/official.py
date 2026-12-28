"""Published figures, straight from the central bank that publishes them, for the questions that ask about them.

About one ForecastBench question in ten asks whether a central bank's daily figure will rise. An encyclopedia has
nothing on "the 23 year, 8 month euro-area forward rate"; the bank's own series has every past value. Both services
were read live on 2026-12-28 with no key, and both say automatic use is welcome:

- European Central Bank Data Portal, https://data.ecb.europa.eu/help/api/overview. A documented web service; the
  ECB lets anyone use its figures free of charge if it is named as the source and they are not altered.
- Federal Reserve Bank of New York, https://markets.newyorkfed.org/static/docs/markets-api.html. Its terms allow
  its content to be read "manually or through an automated process", including through the API.

Looked at the same day and left out: FRED, whose terms forbid use with generative AI, although many ForecastBench
questions name its series; and the US Bureau of Labor Statistics, whose keyless allowance is shared by everyone on
one address and was already used up on the first request; and DBnomics, which copies the ECB's figures and was two
weeks behind it, and whose robots file asks unnamed readers to stay away.

Only series whose identity is certain are here. A near match (another bank's rate for the same currency, say) would
be worse than nothing, because the question turns on the exact figure.
"""

from __future__ import annotations

import csv
import io
import math
import re
import threading
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from .research import EmptyAnswerError, Fetch, NoAnswerError, ResearchError, Source, fetch_public, json_body, now_iso

ECB = "European Central Bank"
NY_FED = "Federal Reserve Bank of New York"
VALUES = 10  # two working weeks
SECONDS_BETWEEN_REQUESTS = 1.0
TIMEOUT_SECONDS = 120.0
ECB_SERIES_PER_REQUEST = 6
HALVED_REQUESTS = 2  # how many shared requests may be asked again in halves before the service counts as down
_ECB_ID = re.compile(r"^ECB_([A-Z]{2,5})_([A-Z0-9_]+(?:\.[A-Z0-9_]+)+)$")
# FRED series that are copies of the New York Fed's own: (the rate's address, the field, what it is).
_NY_FED = {
    "DFF": ("unsecured/effr", "percentRate", "Effective federal funds rate, percent"),
    "DFEDTARU": ("unsecured/effr", "targetRateTo", "Federal funds target range, upper limit, percent"),
    "DFEDTARL": ("unsecured/effr", "targetRateFrom", "Federal funds target range, lower limit, percent"),
    "OBFR": ("unsecured/obfr", "percentRate", "Overnight bank funding rate, percent"),
    "SOFR": ("secured/sofr", "percentRate", "Secured overnight financing rate, percent"),
    "SOFR30DAYAVG": ("secured/sofrai", "average30day", "30-day average of the secured overnight financing rate"),
    "SOFR90DAYAVG": ("secured/sofrai", "average90day", "90-day average of the secured overnight financing rate"),
    "SOFR180DAYAVG": ("secured/sofrai", "average180day", "180-day average of the secured overnight financing rate"),
}


@dataclass(frozen=True)
class Series:
    publisher: str
    url: str
    flow: str = ""  # ECB only: the dataset, and the series within it
    key: str = ""
    field: str = ""  # New York Fed only: one address can answer several questions
    title: str = ""


@dataclass(frozen=True)
class Figures:
    source: Source
    newest: date


def _ecb(flow: str, key: str) -> Series:
    query = urllib.parse.urlencode({"lastNObservations": VALUES, "format": "csvdata"})
    return Series(ECB, f"https://data-api.ecb.europa.eu/service/data/{flow}/{key}?{query}", flow, key)


def series_for(source: str, question_id: str) -> Series | None:
    """The series a ForecastBench question is about, or None when it is not one of these two publishers'."""
    if source == "dbnomics" and (found := _ECB_ID.match(question_id)):
        return _ecb(*found.groups())
    if source == "fred" and question_id == "ECBDFR":
        return _ecb("FM", "D.U2.EUR.4F.KR.DFR.LEV")
    if source == "fred" and question_id in _NY_FED:
        path, field, title = _NY_FED[question_id]
        address = f"https://markets.newyorkfed.org/api/rates/{path}/last/{VALUES}.json"
        return Series(NY_FED, address, field=field, title=title)
    return None


def _together(series: list[Series]) -> str:
    """One address for many series of one ECB dataset: every value each part of the key takes, joined by plus signs.

    On 2026-12-28 the service took 4 to 40 seconds for one series and 20 to 70 for six together, and mostly timed out
    on fifteen. So a few neighbours share a request. Series nobody asked for are ignored.
    """
    parts = zip(*(one.key.split(".") for one in series), strict=True)
    return _ecb(series[0].flow, ".".join("+".join(sorted(set(part))) for part in parts)).url


def _ecb_rows(body: bytes) -> dict[str, tuple[str, list[tuple[object, object]]]]:
    """Each series in the answer, by its whole name, with its title and its dated values."""
    text = body.decode("utf-8", errors="replace").strip()
    if not text:
        raise EmptyAnswerError(f"the {ECB} answered with no figures")
    reader = csv.DictReader(io.StringIO(text))
    if not {"KEY", "TIME_PERIOD", "OBS_VALUE"} <= set(reader.fieldnames or []):
        what = "a web page" if text.startswith("<") else "a shape this code does not know"
        raise ResearchError(f"the {ECB} answered with {what} and not with figures")
    found: dict[str, tuple[str, list[tuple[object, object]]]] = {}
    for row in reader:
        title = row.get("TITLE_COMPL") or row.get("TITLE") or ""
        found.setdefault(row["KEY"], (title, []))[1].append((row["TIME_PERIOD"], row["OBS_VALUE"]))
    return found


def _ny_fed_rows(body: bytes, field: str) -> list[tuple[object, object]]:
    payload = json_body(body, f"the {NY_FED}")
    rows = payload.get("refRates") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ResearchError(f"the {NY_FED} answered in a shape this code does not know")
    if rows and not any(field in row for row in rows):
        raise ResearchError(f"the {NY_FED} answered without the figure {field}")
    return [(row.get("effectiveDate"), row.get(field)) for row in rows]


def _clean(rows: list[tuple[object, object]]) -> list[tuple[date, str]]:
    """Dated numbers only, newest first, each figure as it was published. A missing value is left out, never zero."""
    kept = {}
    for day, value in rows:
        try:
            if math.isfinite(float(str(value))):
                kept[date.fromisoformat(str(day))] = str(value)
        except ValueError:
            continue
    return sorted(kept.items(), reverse=True)


def _slow_fetch(url: str) -> bytes:
    return fetch_public(url, timeout=TIMEOUT_SECONDS, tries=2)


class OfficialSeries:
    """Reads each address once a run, one at a time, with a pause between them. A failed address is not asked again."""

    def __init__(
        self,
        fetch: Fetch = _slow_fetch,
        clock: Callable[[], str] = now_iso,
        pause: Callable[[float], None] = time.sleep,
    ) -> None:
        self._fetch, self._clock, self._pause = fetch, clock, pause
        self._bodies: dict[str, tuple[bytes, str] | ResearchError] = {}
        self._address: dict[Series, str] = {}  # the shared address each ECB series was asked for at
        self._asked_before = False
        self._halved: set[str] = set()  # shared addresses split in two, and the smaller ones that are not split again
        self._asked_once_only: set[str] = set()
        self._lock = threading.Lock()

    def plan(self, wanted: list[Series]) -> None:
        """Say which series a run will need, so that neighbours in the ECB's lists share a request. Reads nothing."""
        datasets: dict[tuple[str, int], set[Series]] = {}
        for one in wanted:
            if one.publisher == ECB:
                datasets.setdefault((one.flow, one.key.count(".")), set()).add(one)
        for members in datasets.values():
            ordered = sorted(members, key=lambda one: one.key)
            for start in range(0, len(ordered), ECB_SERIES_PER_REQUEST):
                together = ordered[start : start + ECB_SERIES_PER_REQUEST]
                self._address |= dict.fromkeys(together, _together(together))

    def _body(self, url: str) -> tuple[bytes, str]:
        with self._lock:
            if url not in self._bodies:
                if self._asked_before:
                    self._pause(SECONDS_BETWEEN_REQUESTS)
                self._asked_before = True
                try:
                    self._bodies[url] = (self._fetch(url), self._clock())
                except ResearchError as error:
                    self._bodies[url] = error
            kept = self._bodies[url]
        if isinstance(kept, ResearchError):
            raise kept
        return kept

    def _shared_body(self, series: Series) -> tuple[bytes, str]:
        """A shared request the bank never answered is asked once more in two halves. A refusal is never asked again."""
        address = self._address.get(series, series.url)
        try:
            return self._body(address)
        except NoAnswerError:
            members = sorted((one for one, at in self._address.items() if at == address), key=lambda one: one.key)
            if len(members) < 2 or address in self._asked_once_only or len(self._halved) >= HALVED_REQUESTS:
                raise
            middle = (len(members) + 1) // 2
            self._halved.add(address)
            for half in (members[:middle], members[middle:]):
                smaller = _together(half)
                self._address |= dict.fromkeys(half, smaller)
                self._asked_once_only.add(smaller)
            return self._body(self._address[series])

    def read(self, series: Series) -> Figures:
        body, read_at = self._shared_body(series)
        if series.publisher == ECB:
            title, rows = _ecb_rows(body).get(f"{series.flow}.{series.key}", ("", []))
        else:
            title, rows = series.title, _ny_fed_rows(body, series.field)
        values = _clean(rows)
        if not values:
            raise EmptyAnswerError(f"the {series.publisher} answered with no figures for this series")
        listed = ", ".join(f"{day.isoformat()}: {value}" for day, value in values)
        excerpt = f"{title or 'Published figures'}. Source: {series.publisher}. Newest first: {listed}"
        name = f"{series.publisher}, the published figures"
        return Figures(Source(series.url, name, read_at, excerpt), values[0][0])

    def about(self, source: str, question_id: str) -> list[Source]:
        series = series_for(source, question_id)
        return [] if series is None else [self.read(series).source]

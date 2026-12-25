"""The ledger: one JSON object per line, appended and never rewritten.

Format `forecast-ledger/1`. Every line carries `prev`, the sha256 of the line before it (64 zeros for the first),
so a line changed, removed from the middle or reordered by hand breaks the chain and `verify` fails.

What the chain does NOT catch on its own: lines cut from the end, or a whole file rebuilt with a fresh chain.
The chain is only self-consistent. What anchors it is the copy on the default branch: `check_extends` fails
unless the earlier copy is, byte for byte, the start of the new one. CI runs it on every pull request and the
workflows run it before they propose new lines. The other anchors are the head hash each run prints in its
public log, and the platform's own record of what was posted and when.

Two kinds of line:

  forecast  what the bot would say: written BEFORE anything is posted, in a dry run too.
            platform, question_id, resolution_date (ForecastBench dataset questions, otherwise null),
            question_text_sha256, probability, model, sources [{url, title, retrieved_at}], created_at (UTC),
            method_version, community_prediction (the platform's own number at forecast time, or null),
            resolves_by (the date the question itself says it closes or resolves, YYYY-MM-DD, or null when
            the question does not say), dry_run, run_id, entry_id.
  posted    that the forecast with `forecast_entry_id` went to the platform, when, and how.

Once a key (platform, question_id, resolution_date) has a `posted` line, no further forecast or posted line for
that key is accepted. A posted forecast is never rewritten.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import config

GENESIS = "0" * 64
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
Key = tuple[str, str, str | None]


class LedgerError(Exception):
    pass


class AlreadyPostedError(LedgerError):
    pass


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def question_text_hash(question_text: str) -> str:
    """Hash of the question as asked, with runs of whitespace made one space, so the wording is pinned."""
    return sha256_text(" ".join(question_text.split()))


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _canonical(record: dict[str, Any]) -> str:
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True)
class ForecastEntry:
    platform: str
    question_id: str
    question_text_sha256: str
    probability: float
    model: str
    sources: list[dict[str, str]]
    created_at: str
    method_version: str
    dry_run: bool
    run_id: str
    resolution_date: str | None = None
    community_prediction: float | None = None
    resolves_by: str | None = None  # YYYY-MM-DD, when the question carries a close or resolution date

    @property
    def key(self) -> Key:
        return (self.platform, self.question_id, self.resolution_date)


class Ledger:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._cache: tuple[tuple[int, int], str, set[Key], dict[str, dict[str, Any]]] | None = None

    def _lines(self) -> list[str]:
        if not self.path.exists():
            return []
        return [line for line in self.path.read_text(encoding="utf-8").split("\n") if line]

    def records(self) -> Iterator[dict[str, Any]]:
        for line in self._lines():
            yield json.loads(line)

    def verify(self) -> int:
        """Check the chain and each line's own rules. Returns the number of lines. Raises on the first fault."""
        prev = GENESIS
        posted: set[Key] = set()
        forecasts: dict[str, Key] = {}
        lines = self._lines()
        for number, line in enumerate(lines, start=1):
            try:
                record = json.loads(line)
            except json.JSONDecodeError as error:
                raise LedgerError(f"line {number} is not JSON") from error
            if line != _canonical(record):
                raise LedgerError(f"line {number} is not in canonical form; it was edited by hand")
            if record.get("schema") != config.LEDGER_SCHEMA:
                raise LedgerError(f"line {number} has schema {record.get('schema')!r}")
            if record.get("prev") != prev:
                raise LedgerError(f"line {number} does not follow the line before it; the ledger was rewritten")
            key: Key = (record.get("platform"), record.get("question_id"), record.get("resolution_date"))
            if key in posted:
                raise LedgerError(f"line {number} adds to {key}, which was already posted")
            kind = record.get("kind")
            if kind == "forecast":
                _check_forecast(record, number)
                forecasts[record["entry_id"]] = key
            elif kind == "posted":
                if forecasts.get(record.get("forecast_entry_id")) != key:
                    raise LedgerError(f"line {number} marks posted a forecast that is not in the ledger")
                posted.add(key)
            else:
                raise LedgerError(f"line {number} has unknown kind {kind!r}")
            prev = sha256_text(line)
        return len(lines)

    def head(self) -> str:
        """The sha256 of the last line, or 64 zeros for an empty ledger. Printed by each run as a public anchor."""
        lines = self._lines()
        return sha256_text(lines[-1]) if lines else GENESIS

    def check_extends(self, base: str | Path) -> int:
        """Fail unless the file at `base` is, byte for byte, the start of this ledger. Returns the lines added.

        This is the append-only check. `verify` alone passes a ledger whose last lines were cut off, or one
        rebuilt from scratch with a fresh chain; this does not. A base that does not exist is an empty ledger.
        """
        base_path = Path(base)
        old = base_path.read_bytes() if base_path.exists() else b""
        new = self.path.read_bytes() if self.path.exists() else b""
        if len(new) < len(old):
            raise LedgerError(
                f"the ledger is shorter than the earlier copy ({len(new)} bytes against {len(old)}); lines were removed"
            )
        if new[: len(old)] != old:
            raise LedgerError("the ledger does not start with the earlier copy; an earlier line was changed")
        added = new[len(old) :]
        if old and not old.endswith(b"\n"):
            raise LedgerError("the earlier copy does not end with a newline, so it cannot be extended cleanly")
        self.verify()
        return added.count(b"\n")

    def _stamp(self) -> tuple[int, int]:
        if not self.path.exists():
            return (0, 0)
        status = self.path.stat()
        return (status.st_size, status.st_mtime_ns)

    def _state(self) -> tuple[str, set[Key], dict[str, dict[str, Any]]]:
        """Verify, then read. The result is reused while the file is as this object last left it."""
        stamp = self._stamp()
        if self._cache is not None and self._cache[0] == stamp:
            return self._cache[1], self._cache[2], self._cache[3]
        self.verify()
        prev: str = GENESIS
        posted: set[Key] = set()
        forecasts: dict[str, dict[str, Any]] = {}
        for line in self._lines():
            record = json.loads(line)
            if record["kind"] == "posted":
                posted.add((record["platform"], record["question_id"], record["resolution_date"]))
            else:
                forecasts[record["entry_id"]] = record
            prev = sha256_text(line)
        self._cache = (stamp, prev, posted, forecasts)
        return prev, posted, forecasts

    def is_posted(self, key: Key) -> bool:
        return key in self._state()[1]

    def _append(self, record: dict[str, Any], prev: str) -> dict[str, Any]:
        return self._append_all([record], prev)[0]

    def _append_all(self, bodies: Sequence[dict[str, Any]], prev: str) -> list[dict[str, Any]]:
        """Chain the lines and put them in the file with one write, so several lines land together or not at all."""
        records, lines = [], []
        for body in bodies:
            record = {**body, "schema": config.LEDGER_SCHEMA, "prev": prev}
            line = _canonical(record)
            records.append(record)
            lines.append(line)
            prev = sha256_text(line)
        if not lines:
            return []
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(descriptor, "".join(line + "\n" for line in lines).encode("utf-8"))
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        if self._cache is not None:
            # Carry the verified state forward by the lines just written. Any other change to the file
            # changes its size or its modified time, and the next read then verifies it all again.
            _, _, posted, forecasts = self._cache
            for record in records:
                if record["kind"] == "posted":
                    posted.add((record["platform"], record["question_id"], record["resolution_date"]))
                else:
                    forecasts[record["entry_id"]] = record
            self._cache = (self._stamp(), prev, posted, forecasts)
        return records

    def append_forecast(self, entry: ForecastEntry) -> dict[str, Any]:
        prev, posted, _ = self._state()
        if entry.key in posted:
            raise AlreadyPostedError(f"{entry.key} was already posted; a posted forecast is never rewritten")
        body = {
            "kind": "forecast",
            "platform": entry.platform,
            "question_id": entry.question_id,
            "resolution_date": entry.resolution_date,
            "question_text_sha256": entry.question_text_sha256,
            "probability": entry.probability,
            "model": entry.model,
            "sources": entry.sources,
            "created_at": entry.created_at,
            "method_version": entry.method_version,
            "community_prediction": entry.community_prediction,
            "resolves_by": entry.resolves_by,
            "dry_run": entry.dry_run,
            "run_id": entry.run_id,
        }
        _check_forecast({**body, "entry_id": "pending"}, 0)
        body["entry_id"] = sha256_text(_canonical(body) + prev)[:32]
        return self._append(body, prev)

    def append_posted(self, forecast_entry_id: str, *, posted_at: str, via: str) -> dict[str, Any]:
        return self.append_posted_many([forecast_entry_id], posted_at=posted_at, via=via)[0]

    def append_posted_many(
        self, forecast_entry_ids: Sequence[str], *, posted_at: str, via: str
    ) -> list[dict[str, Any]]:
        """Mark several forecasts posted: all of them or none. Every one is checked before any line is written."""
        prev, posted, forecasts = self._state()
        bodies: list[dict[str, Any]] = []
        in_this_batch: set[Key] = set()
        for forecast_entry_id in forecast_entry_ids:
            forecast = forecasts.get(forecast_entry_id)
            if forecast is None:
                raise LedgerError(f"no forecast {forecast_entry_id} in the ledger; write the forecast first")
            if forecast["dry_run"]:
                raise LedgerError("a dry-run forecast cannot be marked posted")
            key: Key = (forecast["platform"], forecast["question_id"], forecast["resolution_date"])
            if key in posted or key in in_this_batch:
                raise AlreadyPostedError(f"{key} was already posted")
            in_this_batch.add(key)
            bodies.append(
                {
                    "kind": "posted",
                    "platform": key[0],
                    "question_id": key[1],
                    "resolution_date": key[2],
                    "forecast_entry_id": forecast_entry_id,
                    "posted_at": posted_at,
                    "via": via,
                }
            )
        return self._append_all(bodies, prev)

    def posted_forecasts(self) -> list[dict[str, Any]]:
        _, _, forecasts = self._state()
        ids = [r["forecast_entry_id"] for r in self.records() if r["kind"] == "posted"]
        return [forecasts[i] for i in ids]

    def forecasts(self, *, dry_run: bool | None = None) -> list[dict[str, Any]]:
        return [r for r in self.records() if r["kind"] == "forecast" and (dry_run is None or r["dry_run"] is dry_run)]


def _check_forecast(record: dict[str, Any], number: int) -> None:
    where = f"line {number}" if number else "the new forecast"
    p = record.get("probability")
    if isinstance(p, bool) or not isinstance(p, (int, float)):
        raise LedgerError(f"{where} has no probability")
    if not config.PROBABILITY_MIN <= p <= config.PROBABILITY_MAX:
        raise LedgerError(f"{where} has probability {p} outside {config.PROBABILITY_MIN} to {config.PROBABILITY_MAX}")
    sources = record.get("sources")
    if (
        not isinstance(sources, list)
        or len(sources) < 1
        or not all(isinstance(s, dict) and s.get("url") for s in sources)
    ):
        raise LedgerError(f"{where} has no research source")
    for name in ("platform", "question_id", "question_text_sha256", "model", "created_at", "method_version", "run_id"):
        if not isinstance(record.get(name), str) or not record[name]:
            raise LedgerError(f"{where} is missing {name}")
    resolves_by = record.get("resolves_by")
    if resolves_by is not None and not (isinstance(resolves_by, str) and _ISO_DATE.match(resolves_by)):
        raise LedgerError(f"{where} has a resolves_by that is not a date like 2027-01-31")
    if not isinstance(record.get("dry_run"), bool):
        raise LedgerError(f"{where} does not say whether it was a dry run")

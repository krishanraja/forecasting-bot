import json

import pytest

from forecast_bot import config
from forecast_bot.ledger import AlreadyPostedError, ForecastEntry, Ledger, LedgerError, question_text_hash

SOURCE = {"url": "https://en.wikipedia.org/wiki/Example", "title": "Example", "retrieved_at": "2026-12-25T00:00:00Z"}


def entry(question_id="q1", probability=0.4, dry_run=False, sources=None, **extra) -> ForecastEntry:
    return ForecastEntry(
        platform="metaculus",
        question_id=question_id,
        question_text_sha256=question_text_hash("Will it rain?"),
        probability=probability,
        model="test-model",
        sources=[SOURCE] if sources is None else sources,
        created_at="2026-12-25T00:00:01Z",
        method_version=config.METHOD_VERSION,
        dry_run=dry_run,
        run_id="run-1",
        **extra,
    )


def test_a_forecast_line_carries_every_field_the_record_needs(tmp_path):
    ledger = Ledger(tmp_path / "l.jsonl")
    record = ledger.append_forecast(entry(community_prediction=0.6))
    for name in (
        "question_id",
        "question_text_sha256",
        "probability",
        "model",
        "sources",
        "created_at",
        "method_version",
        "community_prediction",
        "prev",
        "entry_id",
    ):
        assert name in record
    assert record["sources"] == [SOURCE]
    assert ledger.verify() == 1


def test_the_question_hash_pins_the_wording_and_ignores_spacing():
    assert question_text_hash("Will  it\nrain?") == question_text_hash("Will it rain?")
    assert question_text_hash("Will it rain?") != question_text_hash("Will it snow?")


def test_lines_are_appended_never_rewritten(tmp_path):
    path = tmp_path / "l.jsonl"
    ledger = Ledger(path)
    ledger.append_forecast(entry("q1"))
    first = path.read_text()
    ledger.append_forecast(entry("q2"))
    assert path.read_text().startswith(first)
    assert ledger.verify() == 2


def _three_lines(tmp_path):
    path = tmp_path / "l.jsonl"
    ledger = Ledger(path)
    for name in ("q1", "q2", "q3"):
        ledger.append_forecast(entry(name))
    return path, ledger


def test_a_changed_line_is_caught(tmp_path):
    path, ledger = _three_lines(tmp_path)
    lines = path.read_text().splitlines()
    record = json.loads(lines[0])
    record["probability"] = 0.9
    lines[0] = json.dumps(record, sort_keys=True, separators=(",", ":"))
    path.write_text("\n".join(lines) + "\n")
    with pytest.raises(LedgerError, match="rewritten"):
        ledger.verify()


def test_a_removed_line_is_caught(tmp_path):
    path, ledger = _three_lines(tmp_path)
    lines = path.read_text().splitlines()
    path.write_text("\n".join([lines[0], lines[2]]) + "\n")
    with pytest.raises(LedgerError):
        ledger.verify()


def test_reordered_lines_are_caught(tmp_path):
    path, ledger = _three_lines(tmp_path)
    lines = path.read_text().splitlines()
    path.write_text("\n".join([lines[1], lines[0], lines[2]]) + "\n")
    with pytest.raises(LedgerError):
        ledger.verify()


def test_nothing_is_appended_to_a_broken_ledger(tmp_path):
    path, ledger = _three_lines(tmp_path)
    path.write_text(path.read_text().replace("q2", "qX"))
    with pytest.raises(LedgerError):
        ledger.append_forecast(entry("q4"))


def test_a_posted_forecast_is_never_rewritten(tmp_path):
    ledger = Ledger(tmp_path / "l.jsonl")
    record = ledger.append_forecast(entry("q1", 0.4))
    ledger.append_posted(record["entry_id"], posted_at="2026-12-25T00:00:02Z", via="test")
    with pytest.raises(AlreadyPostedError):
        ledger.append_forecast(entry("q1", 0.7))
    with pytest.raises(AlreadyPostedError):
        ledger.append_posted(record["entry_id"], posted_at="2026-12-25T00:00:03Z", via="test")
    assert [r["probability"] for r in ledger.posted_forecasts()] == [0.4]
    assert ledger.verify() == 2


def test_a_second_line_for_a_posted_key_written_by_hand_fails_verify(tmp_path):
    path = tmp_path / "l.jsonl"
    ledger = Ledger(path)
    record = ledger.append_forecast(entry("q1"))
    posted = ledger.append_posted(record["entry_id"], posted_at="2026-12-25T00:00:02Z", via="test")
    from forecast_bot.ledger import _canonical, sha256_text

    forged = {**record, "probability": 0.9, "prev": sha256_text(_canonical(posted))}
    path.write_text(path.read_text() + _canonical(forged) + "\n")
    with pytest.raises(LedgerError, match="already posted"):
        ledger.verify()


def test_posted_needs_a_forecast_written_first(tmp_path):
    ledger = Ledger(tmp_path / "l.jsonl")
    with pytest.raises(LedgerError, match="write the forecast first"):
        ledger.append_posted("nope", posted_at="2026-12-25T00:00:02Z", via="test")


def test_a_dry_run_forecast_cannot_be_marked_posted(tmp_path):
    ledger = Ledger(tmp_path / "l.jsonl")
    record = ledger.append_forecast(entry(dry_run=True))
    with pytest.raises(LedgerError, match="dry-run"):
        ledger.append_posted(record["entry_id"], posted_at="2026-12-25T00:00:02Z", via="test")


def test_the_ledger_refuses_a_forecast_with_no_source(tmp_path):
    ledger = Ledger(tmp_path / "l.jsonl")
    with pytest.raises(LedgerError, match="no research source"):
        ledger.append_forecast(entry(sources=[]))
    assert not (tmp_path / "l.jsonl").exists()


@pytest.mark.parametrize("p", [0.0, 0.019, 0.981, 1.0])
def test_the_ledger_refuses_a_probability_outside_the_band(tmp_path, p):
    with pytest.raises(LedgerError, match="outside"):
        Ledger(tmp_path / "l.jsonl").append_forecast(entry(probability=p))


def test_an_empty_or_missing_ledger_verifies_as_zero_lines(tmp_path):
    assert Ledger(tmp_path / "missing.jsonl").verify() == 0


def _six_lines(path):
    ledger = Ledger(path)
    for name in ("a", "b", "c"):
        record = ledger.append_forecast(entry(question_id=name))
        ledger.append_posted(record["entry_id"], posted_at="2026-12-25T00:00:02Z", via="test")
    return ledger


def test_cutting_lines_off_the_end_passes_verify_but_fails_the_append_check(tmp_path):
    base = tmp_path / "base.jsonl"
    _six_lines(base)
    cut = tmp_path / "cut.jsonl"
    cut.write_text("".join(base.read_text().splitlines(keepends=True)[:4]))
    assert Ledger(cut).verify() == 4, "the chain alone does not see a missing tail; that is why check_extends exists"
    with pytest.raises(LedgerError, match="shorter than the earlier copy"):
        Ledger(cut).check_extends(base)


def test_a_ledger_rebuilt_with_a_fresh_chain_passes_verify_but_fails_the_append_check(tmp_path):
    base = tmp_path / "base.jsonl"
    _six_lines(base)
    rebuilt = Ledger(tmp_path / "rebuilt.jsonl")
    for name in ("a", "b", "c"):
        record = rebuilt.append_forecast(entry(question_id=name, probability=0.9 if name == "a" else 0.4))
        rebuilt.append_posted(record["entry_id"], posted_at="2026-12-25T00:00:02Z", via="test")
    assert rebuilt.verify() == 6
    with pytest.raises(LedgerError, match="an earlier line was changed"):
        rebuilt.check_extends(base)


def test_a_ledger_that_only_grew_passes_the_append_check_and_counts_what_was_added(tmp_path):
    base = tmp_path / "base.jsonl"
    _six_lines(base)
    grown = tmp_path / "grown.jsonl"
    grown.write_bytes(base.read_bytes())
    Ledger(grown).append_forecast(entry(question_id="d"))
    assert Ledger(grown).check_extends(base) == 1
    assert Ledger(grown).check_extends(grown) == 0
    assert Ledger(grown).check_extends(tmp_path / "no-such-file.jsonl") == 7, "no earlier copy is an empty ledger"


def test_an_append_check_still_runs_the_chain_check(tmp_path):
    base = tmp_path / "base.jsonl"
    _six_lines(base)
    grown = tmp_path / "grown.jsonl"
    grown.write_bytes(base.read_bytes() + b'{"kind":"forecast"}\n')
    with pytest.raises(LedgerError):
        Ledger(grown).check_extends(base)


def test_the_head_is_the_hash_of_the_last_line(tmp_path):
    ledger = Ledger(tmp_path / "l.jsonl")
    assert ledger.head() == "0" * 64
    first = ledger.append_forecast(entry())
    second = ledger.append_forecast(entry(question_id="q2"))
    assert second["prev"] != first["prev"] and ledger.head() != second["prev"] and len(ledger.head()) == 64
    third = ledger.append_forecast(entry(question_id="q3"))
    assert third["prev"] != ledger.head()


def test_a_line_rewritten_out_of_canonical_form_fails_verify_even_as_the_last_line(tmp_path):
    """The chain covers a line only through the line after it, so the last line needs this check of its own."""
    path = tmp_path / "l.jsonl"
    ledger = Ledger(path)
    ledger.append_forecast(entry("q1"))
    ledger.append_forecast(entry("q2"))
    first, last = path.read_text().splitlines()
    same_record = json.loads(last)
    for rewritten in (
        json.dumps(same_record),  # the same fields and values, spaced as a hand or an editor would
        json.dumps(dict(reversed(same_record.items())), separators=(",", ":")),  # keys in another order
        last + " ",
    ):
        assert json.loads(rewritten) == same_record
        path.write_text(first + "\n" + rewritten + "\n")
        with pytest.raises(LedgerError, match="line 2 is not in canonical form"):
            Ledger(path).verify()
    path.write_text(first + "\n" + last + "\n")
    assert Ledger(path).verify() == 2


def test_several_forecasts_are_marked_posted_together_or_not_at_all(tmp_path):
    path = tmp_path / "l.jsonl"
    ledger = Ledger(path)
    ids = [ledger.append_forecast(entry(f"q{i}"))["entry_id"] for i in range(3)]
    dry = ledger.append_forecast(entry("q9", dry_run=True))["entry_id"]
    before = path.read_bytes()
    for bad in ([*ids, "not-in-the-ledger"], [*ids, dry], [*ids, ids[0]]):
        with pytest.raises(LedgerError):
            ledger.append_posted_many(bad, posted_at="2026-12-25T00:00:02Z", via="test")
        assert path.read_bytes() == before, "three were good, and none of them may be written"
    assert len(ledger.append_posted_many(ids, posted_at="2026-12-25T00:00:02Z", via="test")) == 3
    assert Ledger(path).verify() == 7 and len(ledger.posted_forecasts()) == 3
    with pytest.raises(AlreadyPostedError):
        ledger.append_posted_many([ids[1]], posted_at="2026-12-25T00:00:03Z", via="test")


def test_resolves_by_is_a_date_or_nothing(tmp_path):
    ledger = Ledger(tmp_path / "l.jsonl")
    assert ledger.append_forecast(entry("q1"))["resolves_by"] is None
    assert ledger.append_forecast(entry("q2", resolves_by="2027-01-31"))["resolves_by"] == "2027-01-31"
    with pytest.raises(LedgerError, match="resolves_by"):
        ledger.append_forecast(entry("q3", resolves_by="next spring"))
    assert ledger.verify() == 2

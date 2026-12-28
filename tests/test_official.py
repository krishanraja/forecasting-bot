"""The central banks' own figures: which questions they answer, and what a bad answer is called."""

import json
import urllib.parse
from datetime import date

import pytest

from conftest import FIXTURES
from forecast_bot import forecastbench as fb
from forecast_bot import official
from forecast_bot.cli import make_official
from forecast_bot.guardrails import RunBudget
from forecast_bot.ledger import Ledger
from forecast_bot.model_client import FixtureModelClient
from forecast_bot.official import OfficialSeries, series_for
from forecast_bot.research import EmptyAnswerError, NoAnswerError, ResearchError, Source, assert_public

CURVE = (FIXTURES / "ecb" / "yield-curve.csv").read_bytes()
EFFR = (FIXTURES / "nyfed" / "effr.json").read_bytes()
SOFRAI = (FIXTURES / "nyfed" / "sofrai.json").read_bytes()
FORWARD = "ECB_YC_B.U2.EUR.4F.G_N_A.SV_C_YM.IF_17Y4M"
SPOT = "ECB_YC_B.U2.EUR.4F.G_N_C.SV_C_YM.SR_25Y7M"


def figures(answer):
    fetch = answer if callable(answer) else lambda url: answer
    return OfficialSeries(fetch=fetch, clock=lambda: "2026-12-28T00:00:00Z", pause=lambda s: None)


def test_a_recorded_ecb_answer_gives_the_questions_own_series_newest_first():
    (source,) = figures(CURVE).about("dbnomics", FORWARD)
    assert "2026-12-24: 4.0131338001, 2026-12-23: 4.0266296497" in source.excerpt
    assert "European Central Bank" in source.excerpt, "the bank asks to be named"
    assert "/YC/B.U2.EUR.4F.G_N_A.SV_C_YM.IF_17Y4M?" in source.url and source.retrieved_at == "2026-12-28T00:00:00Z"
    assert_public(source.url)
    (other,) = figures(CURVE).about("dbnomics", SPOT)
    assert "2026-12-24: 4.4574525062" in other.excerpt


def test_a_recorded_new_york_fed_answer_gives_each_question_its_own_figure():
    rows = json.loads(EFFR)["refRates"]
    for question, name in [("DFF", "percentRate"), ("DFEDTARU", "targetRateTo"), ("DFEDTARL", "targetRateFrom")]:
        (source,) = figures(EFFR).about("fred", question)
        assert f"{rows[0]['effectiveDate']}: {rows[0][name]}" in source.excerpt
        assert_public(source.url)
    (average,) = figures(SOFRAI).about("fred", "SOFR180DAYAVG")
    assert str(json.loads(SOFRAI)["refRates"][0]["average180day"]) in average.excerpt


@pytest.mark.parametrize(
    ("source", "question"),
    [
        ("fred", "DGS10"),
        ("fred", "DEXUSEU"),
        ("polymarket", FORWARD),
        ("dbnomics", "METEOFRANCE_TEMPERATURE_celsius.07110.D"),
        ("dbnomics", "ECB_YC_B.U2/../../x"),
        ("dbnomics", "ECB_YC_B.U2?x=1"),
        ("yfinance", "DFF"),
    ],
)
def test_a_question_that_is_not_exactly_one_of_these_series_gets_nothing_and_no_read(source, question):
    assert series_for(source, question) is None
    assert figures(lambda url: pytest.fail("nothing to read")).about(source, question) == []


def test_many_series_of_one_dataset_are_one_request_and_a_rate_shared_by_questions_is_read_once():
    asked = []

    def fetch(url):
        asked.append(url)
        return CURVE if "ecb" in url else EFFR

    given = [("dbnomics", FORWARD), ("dbnomics", SPOT), ("fred", "DFF"), ("fred", "DFEDTARU")]
    reader = figures(fetch)
    reader.plan([series_for(*one) for one in given])
    assert asked == [] and all(reader.about(*one) for one in given)
    assert len(asked) == 2
    path = urllib.parse.urlsplit(asked[0]).path
    assert path == "/service/data/YC/B.U2.EUR.4F.G_N_A+G_N_C.SV_C_YM.IF_17Y4M+SR_25Y7M"
    [assert_public(url) for url in asked]


@pytest.mark.parametrize(
    ("body", "error", "says"),
    [
        (b"", EmptyAnswerError, "no figures"),
        (CURVE.split(b"\n")[0], EmptyAnswerError, "no figures"),
        (b"<html>Just a moment...</html>", ResearchError, "a web page"),
        (b"a,b\n1,2\n", ResearchError, "a shape this code does not know"),
        (CURVE.replace(b",4.0", b",NaN,"), EmptyAnswerError, "no figures"),
        (CURVE.replace(b"IF_17Y4M", b"IF_99Y9M"), EmptyAnswerError, "for this series"),
    ],
)
def test_an_ecb_answer_with_no_figures_has_a_name_and_is_never_a_zero(body, error, says):
    with pytest.raises(error, match=says):
        figures(body).about("dbnomics", FORWARD)


@pytest.mark.parametrize(
    ("body", "error", "says"),
    [
        (b"", ResearchError, "an empty body"),
        (b"<html>", ResearchError, "a web page"),
        (b"[]", ResearchError, "a shape this code does not know"),
        (b'{"refRates":[]}', EmptyAnswerError, "no figures"),
        (b'{"refRates":[{"effectiveDate":"2026-12-23"}]}', ResearchError, "without the figure percentRate"),
        (b'{"refRates":[{"effectiveDate":"2026-12-23","percentRate":null}]}', EmptyAnswerError, "no figures"),
    ],
)
def test_a_new_york_fed_answer_with_no_figures_has_a_name_and_is_never_a_zero(body, error, says):
    with pytest.raises(error, match=says):
        figures(body).about("fred", "DFF")


def test_a_long_list_is_split_into_requests_the_bank_can_answer():
    asked = []
    reader = figures(lambda url: asked.append(url) or CURVE)
    names = [f"ECB_YC_B.U2.EUR.4F.G_N_A.SV_C_YM.IF_{n}Y" for n in range(10, 23)]
    reader.plan([series_for("dbnomics", name) for name in names])
    for name in names:
        with pytest.raises(EmptyAnswerError):
            reader.about("dbnomics", name)
    assert [url.count("IF_") for url in asked] == [6, 6, 1]


def test_a_host_that_failed_is_not_asked_again_for_the_next_question():
    asked = []

    def down(url):
        asked.append(url)
        raise ResearchError("data-api.ecb.europa.eu answered HTTP 503")

    reader = figures(down)
    reader.plan([series_for("dbnomics", FORWARD), series_for("dbnomics", SPOT)])
    for question in (FORWARD, SPOT):
        with pytest.raises(ResearchError, match="HTTP 503"):
            reader.about("dbnomics", question)
    assert len(asked) == 1


def test_a_shared_request_the_bank_never_answered_is_asked_once_more_in_halves():
    asked = []

    def slow(url):
        asked.append(url)
        if "+" in url:
            raise NoAnswerError("data-api.ecb.europa.eu could not be read")
        return CURVE

    reader = figures(slow)
    reader.plan([series_for("dbnomics", FORWARD), series_for("dbnomics", SPOT)])
    assert reader.about("dbnomics", FORWARD) and reader.about("dbnomics", SPOT)
    assert len(asked) == 3


def test_a_bank_that_is_down_is_asked_a_bounded_number_of_times():
    asked = []

    def down(url):
        asked.append(url)
        raise NoAnswerError("data-api.ecb.europa.eu could not be read")

    reader = figures(down)
    names = [f"ECB_YC_B.U2.EUR.4F.G_N_A.SV_C_YM.IF_{n}Y" for n in range(10, 34)]
    reader.plan([series_for("dbnomics", name) for name in names])
    for name in names * 2:
        with pytest.raises(NoAnswerError):
            reader.about("dbnomics", name)
    assert len(asked) == 4 + 2 * 2  # four shared requests, and two of them asked again in halves


def test_the_newest_day_is_reported_so_a_stale_series_can_be_seen():
    assert figures(CURVE).read(series_for("dbnomics", FORWARD)).newest == date(2026, 12, 24)


# In a forecast


class Wikipedia:
    name = "stand-in"

    def __init__(self, error=None):
        self.error = error

    def research(self, question_text):
        if self.error:
            raise self.error
        return [Source("https://en.wikipedia.org/wiki/Bond", "Bond", "t", "A bond.")]


def build(payload, tmp_path, researcher, reader):
    payload = {**payload, "questions": [q for q in payload["questions"] if q["id"] == FORWARD]}
    asked = []

    def reply(prompt):
        asked.append(prompt)
        return "\n".join(f"{day}: 50%" for day in payload["questions"][0]["resolution_dates"])

    ledger = Ledger(tmp_path / "ledger.jsonl")
    forecasts, problems = fb.forecast_question_set(
        fb.parse_question_set(payload),
        model=FixtureModelClient(reply),
        researcher=researcher,
        ledger=ledger,
        budget=RunBudget(),
        dry_run=True,
        run_id="t",
        today=date(2026, 12, 28),
        official=reader,
    )
    return forecasts, problems, asked, ledger


def test_the_model_is_shown_the_banks_figures_and_the_ledger_names_them(question_set_payload, tmp_path):
    forecasts, problems, asked, ledger = build(question_set_payload, tmp_path, Wikipedia(), figures(CURVE))
    assert forecasts and problems == [] and "2026-12-24: 4.0131338001" in asked[0] and "A bond." in asked[0]
    assert next(ledger.records())["sources"][0]["url"].startswith("https://data-api.ecb.europa.eu/")


def test_one_source_failing_is_written_down_and_the_other_is_used(question_set_payload, tmp_path):
    busy = Wikipedia(ResearchError("en.wikipedia.org answered HTTP 429"))
    forecasts, problems, _, _ = build(question_set_payload, tmp_path / "a", busy, figures(CURVE))
    assert forecasts and "official figures alone" in problems[0] and "HTTP 429" in problems[0]
    forecasts, problems, _, _ = build(question_set_payload, tmp_path / "b", Wikipedia(), figures(b"<html>"))
    assert forecasts and "official figures were not read" in problems[0]
    forecasts, problems, _, _ = build(question_set_payload, tmp_path / "c", busy, figures(b"<html>"))
    assert forecasts == [] and len(problems) == 2


def test_a_fixture_run_reads_no_figures(question_set_payload):
    given = fb.parse_question_set(question_set_payload)
    assert make_official("fixture", given) is None and isinstance(make_official("wikipedia", given), OfficialSeries)
    assert official.TIMEOUT_SECONDS >= 60, "the ECB took 30 seconds for one answer when it was measured"

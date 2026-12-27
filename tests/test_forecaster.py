import asyncio

import pytest

from forecast_bot import config
from forecast_bot.forecaster import ParseError, parse_dated_probabilities, parse_probability
from test_metaculus_bot import make, questions


@pytest.mark.parametrize(
    "line",
    [
        "Probability: 12%",
        "**Probability: 12%**",
        "**Probability:** 12%",
        "**Probability**: **12%**",
        "Probability: 12\u202f%",
        "`Probability: 12 %`",
        "__Probability:__ 12%",
    ],
)
def test_an_answer_set_in_bold_is_still_the_answer(line):
    assert parse_probability(f"Reasons.\n\n{line}\n") == pytest.approx(0.12)


@pytest.mark.parametrize(
    "line",
    [
        "Probability: 10-15%",
        "Probability: <5%",
        "Probability: about 12%",
        "Probability: 12",
        "Probability: 120%",
        "I would say 12%",
        "",
    ],
)
def test_an_unclear_answer_is_no_forecast(line):
    with pytest.raises(ParseError):
        parse_probability(f"Reasons.\n\n{line}")


def test_the_last_answer_wins():
    assert parse_probability("Probability: 40%\nOn reflection.\n**Probability:** 12%") == pytest.approx(0.12)


def test_dated_lines_may_be_bold_and_must_stand_alone():
    text = "**2027-01-01: 60%**\n- not 2027-02-01: 70% here\n**2027-03-01**: 80%"
    dates = ["2027-01-01", "2027-02-01", "2027-03-01"]
    assert parse_dated_probabilities(text, dates) == {"2027-01-01": 0.6, "2027-03-01": 0.8}


def test_a_reply_that_cannot_be_read_is_kept_and_not_forecast(tmp_path, caplog):
    reports = tmp_path / "reports"
    reply = "Long reasons that must not reach the public log. Likely no."
    bot, fake, ledger = make(tmp_path, submit=False, reply=reply, reports_dir=reports)
    results = asyncio.run(bot.forecast_questions(questions(), return_exceptions=True))
    assert results and all(isinstance(r, BaseException) for r in results)
    kept = list((reports / "unread").glob("*.md"))
    assert kept and all(path.read_text("utf-8") == reply for path in kept)
    assert not list(reports.glob("*.md")) and not ledger.path.exists()
    assert "must not reach the public log" not in caplog.text


def test_there_is_room_for_the_answer_after_the_thinking():
    assert config.FLEET_MAX_TOKENS >= 3000

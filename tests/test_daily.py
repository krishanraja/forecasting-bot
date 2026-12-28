"""The daily reading: what it counts, when it fails, and that it cannot reach anything that posts, spends or records."""

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest

from conftest import FIXTURES, REPO
from forecast_bot import crowd, daily, entry, official, research
from forecast_bot.research import ResearchError, assert_public

NOW = datetime(2026, 12, 28, 5, 37, tzinfo=UTC)
NEWS = (FIXTURES / "wikipedia" / "current-events-2026-12-25-26.json").read_bytes()
ARTICLES = (FIXTURES / "wikipedia" / "search-nepa.json").read_bytes()
CURVE = (FIXTURES / "ecb" / "yield-curve.csv").read_bytes()
EFFR = (FIXTURES / "nyfed" / "effr.json").read_bytes()
NOTHING = b'{"batchcomplete":true}'


def question(number, source="polymarket", text=None, key=None):
    return {
        "id": key or f"0x{number}",
        "source": source,
        "question": text or f"Will town{number} elect person{number}?",
        "url": f"https://polymarket.com/market/{number}",
        "market_info_close_datetime": (NOW + timedelta(days=60)).isoformat(),
    }


SERIES = [
    question(0, "dbnomics", key="ECB_YC_B.U2.EUR.4F.G_N_A.SV_C_YM.IF_17Y4M"),
    question(0, "dbnomics", key="ECB_YC_B.U2.EUR.4F.G_N_C.SV_C_YM.SR_25Y7M"),
    question(0, "fred", key="DFF"),
    question(0, "fred", key="DGS10"),
]


class World:
    """Every host the reading asks, each with an answer that can be swapped for a bad one."""

    def __init__(self, **answers):
        self.asked = []
        markets = [question(n) for n in range(12)]
        self.answers = {
            "pointer": b"2026-12-20-llm.json",
            "set": json.dumps({"questions": [*markets, *SERIES]}).encode(),
            "prices": json.dumps([self.market(item) for item in markets]).encode(),
            "news": NEWS,
            "articles": ARTICLES,
            "ecb": CURVE,
            "fed": EFFR,
            **answers,
        }

    @staticmethod
    def market(item):
        shares = {"outcomes": '["Yes", "No"]', "outcomePrices": '["0.3", "0.7"]'}
        return {"conditionId": item["id"], "closed": False, "volumeNum": 50_000, **shares}

    def answer(self, name, url):
        self.asked.append(url)
        given = self.answers[name]
        given = given(url) if callable(given) else given
        if isinstance(given, Exception):
            raise given
        return given

    def crowd(self, url):
        if url.endswith(crowd.LATEST):
            return self.answer("pointer", url)
        return self.answer("set" if url.startswith(crowd.SETS) else "prices", url)

    def fetch(self, url):
        assert_public(url)
        host = {"data-api.ecb.europa.eu": "ecb", "markets.newyorkfed.org": "fed"}
        name = host.get(url.split("/")[2]) or ("news" if "Portal" in url else "articles")
        return self.answer(name, url)

    def read(self, **extra):
        given = {"crowd_read": self.crowd, "fetch": self.fetch, "figures_fetch": self.fetch, "now": NOW}
        return daily.read_all(**given, pause=lambda s: None, **extra)


def counts(reading, group):
    return [reading.count(status, group) for status in daily.STATUSES]


def test_a_good_day_reads_every_source_and_passes():
    reading = World().read()
    assert reading.problems() == [] and reading.questions_in_set == 16 and len(reading.open_questions) == 12
    assert [counts(reading, group)[0] for group in daily.GROUPS] == [1, 1, 1, daily.SEARCHES, 2, 1]
    assert reading.count("read") == len(reading.reads) and len(reading.sources) == 3 * daily.SEARCHES + 3
    text = daily.summary(reading)
    assert "2026-12-28: good" in text and "| **All** | 16 | 16 | 0 | 0 | 0 |" in text and "Not read" not in text


def test_no_question_set_is_a_failure_and_what_depended_on_it_is_unknown_not_nothing():
    for broken in ({"pointer": b"<html>"}, {"set": b""}, {"set": b'{"questions":[]}'}, {"set": b'{"questions":[1]}'}):
        world = World(**broken)
        reading = world.read()
        assert "no questions were read" in reading.problems(), broken
        assert reading.count("refused") >= 4 and "the question set was not read" in daily.summary(reading)
        assert not any("polymarket" in url or "ecb" in url for url in world.asked)


def test_one_host_down_fails_the_day_even_when_the_total_is_high():
    many = [question(0, "dbnomics", key=f"ECB_YC_B.U2.EUR.4F.G_N_A.SV_C_YM.IF_{n}Y") for n in range(1, 60)]
    line = CURVE.decode().splitlines()
    curve = "\n".join([line[0], *[line[3].replace("IF_17Y4M", f"IF_{n}Y") for n in range(1, 60)]]).encode()
    questions = json.dumps({"questions": [*(question(n) for n in range(12)), *many]}).encode()
    reading = World(set=questions, ecb=curve, news=ResearchError("en.wikipedia.org answered HTTP 503")).read()
    assert reading.count("read") / len(reading.reads) > daily.MIN_SHARE_READ
    assert reading.problems() == [f"nothing was read from: {daily.NEWS}"]


def test_under_nine_in_ten_read_fails_and_nine_in_ten_passes():
    def reading(read, other):
        made = daily.Reading(started_at="t", questions_in_set=1, open_questions=[None])
        made.reads = [daily.Read(daily.NEWS, "x", status, "") for status in ["read"] * read + ["empty"] * other]
        return made

    assert reading(9, 1).problems() == []
    assert "89 of 100 expected sources were read, under 90%" in reading(89, 11).problems()
    assert reading(0, 0).problems()


@pytest.mark.parametrize(
    ("group", "broken", "status"),
    [
        (daily.PRICES, {"prices": b"[]"}, "empty"),
        (daily.PRICES, {"prices": b"<html>"}, "refused"),
        (daily.PRICES, {"prices": b'[{"conditionId":"0x1","volumeNum":"many","closed":false}]'}, "refused"),
        (daily.NEWS, {"news": b'{"error":{"code":"maxlag"}}'}, "refused"),
        (daily.ARTICLES, {"articles": NOTHING}, "empty"),
        (daily.ARTICLES, {"articles": b""}, "refused"),
        (official.ECB, {"ecb": CURVE.split(b"\n")[0]}, "empty"),
        (official.ECB, {"ecb": b"<html>"}, "refused"),
        (official.NY_FED, {"fed": b'{"refRates":[]}'}, "empty"),
        (official.NY_FED, {"fed": b""}, "refused"),
    ],
)
def test_each_way_a_source_can_fail_has_its_own_word_and_fails_the_day(group, broken, status):
    reading = World(**broken).read()
    wrong = [r for r in reading.reads if r.group == group]
    assert wrong and {r.status for r in wrong} == {status}
    assert f"nothing was read from: {group}" in reading.problems()
    assert "NOT GOOD ENOUGH" in daily.summary(reading) and wrong[0].detail in daily.summary(reading)


def test_old_answers_are_stale_and_do_not_count_as_read():
    later = {"now": NOW + timedelta(days=17)}
    world = World()
    given = {"crowd_read": world.crowd, "fetch": world.fetch, "figures_fetch": world.fetch, "pause": lambda s: None}
    reading = daily.read_all(**given, **later)
    assert counts(reading, daily.SET) == [0, 0, 0, 1]
    assert counts(reading, official.ECB) == [0, 0, 0, 2] and counts(reading, official.NY_FED) == [0, 0, 0, 1]
    assert reading.problems()


def test_one_failed_figures_request_does_not_stop_the_next_one():
    """Six series share a request, so one failure looks like six. The other request must still be made."""
    names = [f"ECB_YC_B.U2.EUR.4F.G_N_A.SV_C_YM.IF_{n}Y" for n in range(10, 16)] + [SERIES[0]["id"]]
    given = [question(1), *[question(0, "dbnomics", key=name) for name in names]]

    def ecb(url):
        return ResearchError("data-api.ecb.europa.eu could not be read") if "IF_10Y" in url else CURVE

    reading = World(set=json.dumps({"questions": given}).encode(), ecb=ecb).read()
    assert counts(reading, official.ECB) == [1, 0, 6, 0]


def test_old_news_is_stale():
    world = World()
    given = {"crowd_read": world.crowd, "fetch": world.fetch, "figures_fetch": world.fetch, "pause": lambda s: None}
    assert counts(daily.read_all(**given, now=NOW + timedelta(days=5)), daily.NEWS) == [0, 0, 0, 1]


def test_a_host_that_keeps_refusing_is_left_alone_and_the_rest_are_still_counted():
    world = World(articles=ResearchError("en.wikipedia.org answered HTTP 429"))
    reading = world.read()
    assert counts(reading, daily.ARTICLES) == [0, 0, daily.SEARCHES, 0]
    asked = [url for url in world.asked if "generator=search" in url]
    assert len(asked) == daily.GIVE_UP_AFTER


def test_a_slow_host_cannot_use_up_the_whole_run():
    clock = iter(range(0, 10_000, 250))
    reading = World().read(seconds=lambda: next(clock))
    read, _, refused, _ = counts(reading, daily.ARTICLES)
    assert read == 2 and refused == daily.SEARCHES - 2 and "took too long" in daily.summary(reading)


def test_only_public_hosts_are_asked_and_only_ever_to_read():
    requests = []

    def opener(request, timeout):
        requests.append(request)
        return b""

    crowd.fetch(crowd.SETS + crowd.LATEST, opener=opener)
    research.fetch_public("https://en.wikipedia.org/x", opener=opener)
    assert [(r.get_method(), r.data, set(r.headers)) for r in requests] == [("GET", None, {"User-agent"})] * 2
    world = World()
    world.read()
    hosts = {url.split("/")[2] for url in world.asked}
    assert hosts == research.PUBLIC_HOSTS | {crowd.SETS_HOST, crowd.PRICES_HOST}


def test_the_command_writes_its_summary_and_its_exit_code_says_how_it_went(tmp_path, capsys):
    good, bad = World().read(), World(fed=b"").read()
    assert daily.main(["--out-dir", str(tmp_path / "good")], read=lambda: good) == 0
    assert daily.main(["--out-dir", str(tmp_path / "bad")], read=lambda: bad) == 1
    assert "NOT GOOD ENOUGH" in capsys.readouterr().out
    kept = json.loads((tmp_path / "bad" / "reading.json").read_text("utf-8"))
    assert kept["problems"] == bad.problems() and len(kept["open_questions"]) == 12
    assert (tmp_path / "bad" / "summary.md").read_text("utf-8").startswith("# Daily reading")


def test_forecast_bot_sends_read_daily_to_the_reading_and_everything_else_to_the_rest(monkeypatch):
    monkeypatch.setattr(daily, "main", lambda argv: ("daily", argv))
    assert entry.main(["read-daily", "--out-dir", "x"]) == ("daily", ["--out-dir", "x"])
    assert entry.main(["ledger", "verify"]) == 0


# The wall

FORBIDDEN = {"cli", "ledger", "metaculus_bot", "forecastbench", "forecaster", "model_client", "planning", "pending"}
FORBIDDEN |= {"scorer", "guardrails"}


START = """
import sys
{first}
from forecast_bot import daily, entry

def down(url):
    raise daily.ResearchError("down")

daily.main.__kwdefaults__["read"] = lambda: daily.read_all(
    crowd_read=down, fetch=down, figures_fetch=down, pause=lambda s: None
)
sys.argv = ["forecast-bot", "read-daily"]
print("LOADED", entry.main(), *sorted(sys.modules))
"""


def run_in_a_fresh_process(tmp_path, first=""):
    """A whole reading, every host down, started as the workflow starts it. Gives its exit code and what it loaded."""
    script = START.format(first=first)
    done = subprocess.run([sys.executable, "-c", script], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    line = done.stdout.strip().splitlines()[-1].split()
    return line[1], set(line[2:])


def faults(loaded):
    ours = {name.removeprefix("forecast_bot.") for name in loaded if name.startswith("forecast_bot.")}
    return (ours & FORBIDDEN) | {name for name in loaded if name.split(".")[0] in {"forecasting_tools", "litellm"}}


def test_the_reading_never_loads_the_code_that_posts_spends_or_writes_the_ledger(tmp_path):
    code, loaded = run_in_a_fresh_process(tmp_path)
    assert code == "1" and "forecast_bot.daily" in loaded and faults(loaded) == set()
    assert not (tmp_path / "ledger").exists() and [p.name for p in (tmp_path / "out").iterdir()] == ["read-daily"]


def test_the_check_above_can_fail(tmp_path):
    _, loaded = run_in_a_fresh_process(tmp_path, "import forecast_bot.model_client")
    assert "model_client" in faults(loaded)


def test_every_module_is_either_allowed_in_the_reading_or_forbidden_by_name():
    """A new file must be put on one side or the other, so the wall cannot be walked round by accident."""
    allowed = {"__init__", "entry", "daily", "crowd", "compare", "news", "official", "research", "config"}
    present = {path.stem for path in (REPO / "src" / "forecast_bot").glob("*.py")}
    assert present == allowed | FORBIDDEN

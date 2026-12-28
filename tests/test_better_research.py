"""The search plan, the news pages and the comparison with the crowd."""

import json
import threading
import time
import urllib.error
from datetime import UTC, date, datetime, timedelta

import pytest

from conftest import FIXTURES
from forecast_bot import compare, config, crowd
from forecast_bot.cli import main
from forecast_bot.forecaster import binary_prompt, call_model, days_left
from forecast_bot.guardrails import BudgetExceededError, RunBudget
from forecast_bot.model_client import FixtureModelClient, ModelCapReachedError, ModelError, ModelReply
from forecast_bot.news import CurrentEvents, items_of, matching
from forecast_bot.planning import PlannedResearch, parse_searches, plan_prompt
from forecast_bot.research import ResearchError, Source, WikipediaResearch, assert_public, meaning_words

NEWS = (FIXTURES / "wikipedia" / "current-events-2026-12-25-26.json").read_bytes()
QUESTIONS = str(FIXTURES / "metaculus" / "questions.json")
TODAY = date(2026, 12, 27)


def events(fetch=lambda url: NEWS):
    return CurrentEvents(fetch=fetch, clock=lambda: "2026-12-27T00:00:00Z", today=lambda: TODAY)


class FakeWikipedia:
    def __init__(self, pages=None):
        self.asked, self.whole, self.pages = [], [], pages or {}

    def search(self, query):
        self.asked.append(query)
        return [Source(f"https://en.wikipedia.org/wiki/{t}", t, "t", "An excerpt.") for t in self.pages.get(query, [])]

    def research(self, question):
        self.whole.append(question)
        return [Source("https://en.wikipedia.org/wiki/Whole", "Whole", "t", "An excerpt.")]


def planned(reply, wikipedia, news=None, budget=None):
    model = reply if hasattr(reply, "complete") else FixtureModelClient(reply)
    return PlannedResearch(model, budget or RunBudget(), wikipedia, news or events(), today=lambda: TODAY)


# The plan


def test_searches_are_read_however_the_model_dresses_them_and_are_capped():
    dressed = ["**SEARCH:** George Wallace 1968", '- SEARCH: "Faithless elector"', "3. SEARCH: faithless elector"]
    text = "\n".join([*dressed, "SEARCH: a b", "SEARCH: c"])
    assert parse_searches(text) == ["George Wallace 1968", "Faithless elector", "a b"]
    assert parse_searches("I would look up several things.") == []


def test_the_plan_prompt_gives_the_date_and_no_crowd_number():
    prompt = plan_prompt("Will it rain?", TODAY)
    assert "2026-12-27" in prompt and "Will it rain?" in prompt and "%" not in prompt


def test_each_planned_search_is_read_and_a_page_found_twice_is_kept_once():
    wiki = FakeWikipedia({"George Wallace": ["A", "B"], "Third party": ["B", "C"]})
    found = planned("SEARCH: George Wallace\nSEARCH: Third party", wiki).research("Will a third party win a state?")
    assert wiki.asked == ["George Wallace", "Third party"] and wiki.whole == []
    assert [s.title for s in found if "News" not in s.title] == ["A", "B", "C"]


@pytest.mark.parametrize("reply", ["No idea.", "SEARCH: Nothing Is Called This"])
def test_no_plan_or_nothing_found_falls_back_to_the_questions_own_words(reply):
    wiki = FakeWikipedia()
    assert [s.title for s in planned(reply, wiki).research("Will zzz qqq?")] == ["Whole"]
    assert wiki.whole == ["Will zzz qqq?"]


def test_a_failed_plan_falls_back_but_a_reached_cap_stops():
    class Broken(FixtureModelClient):
        error = ModelError("HTTP 502")

        def complete(self, prompt):
            raise self.error

    assert planned(Broken("x"), FakeWikipedia()).research("Will zzz qqq?")
    capped, budget = Broken("x"), RunBudget()
    capped.error = ModelCapReachedError("HTTP 429")
    with pytest.raises(BudgetExceededError):
        planned(capped, FakeWikipedia(), budget=budget).research("Will zzz qqq?")
    assert budget.closed_reason


def test_the_plan_is_counted_in_the_runs_cost():
    budget = RunBudget(max_cost_usd=0.015)

    class Costly(FixtureModelClient):
        def complete(self, prompt):
            return ModelReply(text="SEARCH: x", model="m", cost_usd=0.01)

    planned(Costly("x"), FakeWikipedia(), budget=budget).research("Will zzz qqq?")
    assert budget.model_calls == 1 and budget.cost_usd == pytest.approx(0.01)
    with pytest.raises(BudgetExceededError):
        planned(Costly("x"), FakeWikipedia(), budget=budget).research("Will zzz qqq?")


def test_model_calls_never_overlap():
    busy, overlaps = threading.Lock(), []

    class Slow(FixtureModelClient):
        def complete(self, prompt):
            overlaps.append(not busy.acquire(blocking=False))
            time.sleep(0.02)
            busy.release()
            return ModelReply(text="SEARCH: x", model="m", cost_usd=0.0)

    model, budget = Slow("x"), RunBudget()
    threads = [threading.Thread(target=call_model, args=(model, budget, "p")) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert overlaps == [False] * 5


# The news


def test_a_real_page_becomes_items_with_their_headings_and_no_markup():
    page = json.loads(NEWS)["query"]["pages"][1]
    items = items_of(date(2026, 12, 26), page["revisions"][0]["slots"]["main"]["content"])
    text = " ".join(i.text for i in items)
    assert len(items) > 5 and not any(mark in text for mark in ("[[", "]]", "http", "{{", "'''"))
    assert any(i.text.startswith("Middle Eastern crisis: ") and "Riyadh" in i.text for i in items)


def test_news_on_the_question_is_found_and_other_news_is_not():
    found = events().about(meaning_words("Will a Houthi missile kill anyone in Riyadh before 2027?"))
    assert found and "Riyadh" in found[0].excerpt and found[0].title == "News of 2026-12-26"
    assert_public(found[0].url)
    assert events().about(meaning_words("Will Manchester United win the league?")) == []


def test_words_that_are_everywhere_do_not_make_a_match():
    lines = [f"*United States president item{i}. [https://x.test (X)]" for i in range(40)]
    lines.append("*United States president wealth audit. [https://x.test (X)]")
    items = items_of(TODAY, "\n".join(lines))
    assert matching(items, {"united", "states", "president"}) == []
    assert matching(items, {"united", "states", "president", "wealth"}) == [], "one rare word is a coincidence"
    assert len(matching(items, {"president", "wealth", "audit"})) == 1


def test_one_busy_search_does_not_cost_the_others():
    class Patchy(FakeWikipedia):
        def search(self, query):
            if query == "busy":
                raise ResearchError("en.wikipedia.org answered HTTP 429")
            return super().search(query)

    found = planned("SEARCH: busy\nSEARCH: good", Patchy({"good": ["G"]})).research("Will zzz qqq?")
    assert [s.title for s in found] == ["G"]


def test_one_shared_word_is_not_a_match():
    items = items_of(TODAY, "*Alpha beta. [https://x.test (X)]\n*Alpha gamma. [https://x.test (X)]")
    assert matching(items, {"alpha", "delta"}) == []
    assert [i.text for i in matching(items, {"alpha", "gamma"})] == ["Alpha gamma."]


def test_the_news_is_one_request_a_run_to_the_allowed_host():
    asked = []

    def fetch(url):
        asked.append(url)
        return NEWS

    news = events(fetch)
    news.about({"a"})
    news.about({"b"})
    assert len(asked) == 1 and "December+14" in asked[0]
    assert_public(asked[0])


def test_unread_news_never_stops_a_forecast_and_is_tried_once():
    tries = []

    def down(url):
        tries.append(url)
        raise ResearchError("en.wikipedia.org answered HTTP 429")

    research = planned("SEARCH: x", FakeWikipedia({"x": ["A"]}), events(down))
    assert [s.title for s in research.research("Will zzz qqq?")] == ["A"]
    research.research("Will zzz qqq?")
    assert len(tries) == 1


def test_longer_excerpts_are_asked_for_and_never_past_the_sites_limit():
    assert "exchars=1200" in PlannedResearch(FixtureModelClient("x"), RunBudget())._wikipedia.url_for("q")
    assert "exchars=600" in WikipediaResearch().url_for("q")


# The prompt


def test_the_prompt_counts_the_days_and_puts_sources_above_memory():
    prompt = binary_prompt(question="Q", background="", criteria="", sources=[], today=TODAY, resolves="2027-01-01")
    assert "Days left from today: 5" in prompt and "the source is right" in prompt
    assert days_left(TODAY, None) is None and days_left(TODAY, "2026-01-01") == 0


# The comparison


def rows(count, planned_gap, plain_gap=0.2, far=0):
    return [
        compare.Row(str(i), "u", "Q | with a bar", 0.3, 0.3 + plain_gap, 0.9 if i < far else 0.3 + planned_gap)
        for i in range(count)
    ]


@pytest.mark.parametrize(
    ("given", "word"),
    [
        (rows(19, 0.0), "TOO FEW"),
        (rows(25, 0.05), "PASSED"),
        (rows(25, 0.10), "NOT PASSED"),
        (rows(25, 0.0, far=3), "NOT PASSED"),
        (rows(25, 0.05, plain_gap=0.01), "NOT PASSED"),
    ],
)
def test_the_bar(given, word):
    assert compare.verdict(given)[0] == word


def test_a_question_one_way_missed_is_not_counted_as_agreement():
    given = rows(20, 0.0) + [compare.Row("x", "u", "Q", 0.3, 0.3, None)]
    assert "20 of 21" in compare.verdict(given)[1][0] and "none" in compare.table(given)
    assert compare.verdict(given[1:])[0] == "TOO FEW"


def test_the_worst_answer_is_read_first():
    first = compare.table(rows(3, 0.01, far=1)).splitlines()[2]
    assert "90%" in first and "Q / with a bar" in first


def test_the_command_compares_offline_and_never_touches_the_real_ledger(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    given = json.loads((FIXTURES / "metaculus" / "questions.json").read_text("utf-8"))
    for number, question in enumerate(given):
        question["community_prediction_at_access_time"] = None if number == 0 else 0.4
    (tmp_path / "q.json").write_text(json.dumps(given))
    everything_on = {config.VAR_ALLOW_SUBMISSION: "yes"}
    assert main(["compare", "--research", "fixture", "--questions-file", "q.json"], env=everything_on) == 0
    out = capsys.readouterr().out
    assert "nothing is posted" in out and "TOO FEW" in out and f"{len(given) - 1} of 25" in out
    assert (tmp_path / "out" / "compare" / "report.md").exists() and not (tmp_path / "ledger").exists()


def test_the_paid_route_is_refused_without_its_switch(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["compare", "--model-route", "fleet", "--questions-file", QUESTIONS], env={}) == 2
    assert config.VAR_ALLOW_PAID_MODEL_CALLS in capsys.readouterr().err and not (tmp_path / "out").exists()


# The crowd's questions

NOW = datetime(2026, 12, 27, tzinfo=UTC)
BENCH = json.loads((FIXTURES / "forecastbench" / "2026-12-20-llm.excerpt.json").read_text("utf-8"))


def listed(text, days=60, source="polymarket"):
    closes = (NOW + timedelta(days=days)).isoformat()
    return {
        "id": text,
        "source": source,
        "question": text,
        "url": "https://polymarket.com/market/x",
        "market_info_close_datetime": closes,
        "market_info_resolution_criteria": "By gauge.",
        "freeze_datetime_value": "0.77",
    }


def priced(item, chance=0.31, **changed):
    market = {
        "conditionId": item["id"],
        "closed": False,
        "volumeNum": 50_000,
        "outcomes": '["Yes", "No"]',
        "outcomePrices": json.dumps([str(chance), str(1 - chance)]),
    }
    return {**market, **changed}


def served(items, markets):
    def read(url):
        return json.dumps({"questions": items} if url.startswith(crowd.SETS) else markets).encode()

    return read


def test_only_live_prices_are_used_and_the_old_one_never_reaches_the_model():
    item = listed("Will the Danube freeze in Vienna?")
    (only,) = crowd.questions(5, "s.json", read=served([item], [priced(item)]), now=NOW)
    assert only.crowd == 0.31
    prompt = binary_prompt(question=only.text, background="", criteria=only.criteria, sources=[], today=TODAY)
    assert "0.31" not in prompt and "0.77" not in prompt and "31%" not in prompt


@pytest.mark.parametrize(
    "changed",
    [
        {"closed": True},
        {"volumeNum": 9_999},
        {"outcomes": '["Sinner", "Alcaraz"]'},
        {"outcomePrices": None},
        {"outcomePrices": '["7", "0"]'},
    ],
)
def test_a_market_that_is_shut_thin_or_unclear_gives_no_price(changed):
    item = listed("Will the Danube freeze in Vienna?")
    assert crowd.questions(5, "s.json", read=served([item], [priced(item, **changed)]), now=NOW) == []


def test_the_rule_for_choosing_questions():
    items = [
        listed("Will the Danube freeze in Vienna?"),
        listed("Will the Danube freeze in Budapest or Vienna?"),
        listed("Will copper close at a record?", days=13),
        listed("Will tin close at a record?", days=400),
        listed("Will Kenya elect a new speaker?", source="kalshi"),
        listed("Will Kenya hold a referendum?"),
    ]
    found = crowd.questions(9, "s.json", read=served(items, [priced(i) for i in items]), now=NOW)
    assert sorted("Danube" in q.text for q in found) == [False, True]
    again = crowd.questions(9, "s.json", read=served(items, [priced(i) for i in items]), now=NOW)
    assert found == again


def test_the_real_question_set_is_understood():
    kept = crowd.candidates(BENCH, NOW)
    assert all(k["source"] == "polymarket" and k["question"] for k in kept)


@pytest.mark.parametrize("url", ["https://example.com/x", crowd.SETS.replace("https", "http") + "s.json"])
def test_the_crowds_hosts_are_the_only_ones_read(url):
    with pytest.raises(ResearchError, match="refused"):
        crowd.fetch(url)


def _busy_then(*answers):
    left = list(answers)

    def opener(request, timeout):
        answer = left.pop(0)
        if isinstance(answer, int):
            raise urllib.error.HTTPError(request.full_url, answer, "busy", {"Retry-After": "7"}, None)
        return answer

    return opener


@pytest.mark.parametrize("code", [429, 503])
def test_a_busy_price_list_is_asked_once_more_after_the_wait_it_names(code):
    waits = []
    url = f"https://{crowd.PRICES_HOST}/markets?x=1"
    assert crowd.fetch(url, opener=_busy_then(code, b"[]"), sleep=waits.append) == b"[]" and waits == [7.0]
    with pytest.raises(ResearchError, match=f"HTTP {code}"):
        crowd.fetch(url, opener=_busy_then(code, code, b"[]"), sleep=waits.append)
    assert len(waits) == 2, "one retry, not more"


@pytest.mark.parametrize(
    ("body", "says"),
    [
        (b"", "an empty body"),
        (b"<html>Just a moment...</html>", "a web page"),
        (b'{"error":"too many"}', "a shape this code does not know"),
        (b'["x"]', "a shape this code does not know"),
        (b"[]", "knew none of the 1 markets"),
    ],
)
def test_prices_that_did_not_arrive_are_an_error_and_never_no_prices(body, says):
    item = listed("Will the Danube freeze in Vienna?")

    def read(url):
        return json.dumps({"questions": [item]}).encode() if url.startswith(crowd.SETS) else body

    with pytest.raises(ResearchError, match=says):
        crowd.questions(5, "s.json", read=read, now=NOW)


def test_one_group_of_closed_markets_does_not_cost_the_others():
    towns = [f"Will town{i} elect person{i}?" for i in range(crowd.PRICES_PER_REQUEST + 1)]
    items = [listed(text) for text in towns]
    pool = crowd.candidates({"questions": items}, NOW)
    answers = [json.dumps([priced(i) for i in pool[:-1]]).encode(), b"[]"]

    def read(url):
        return json.dumps({"questions": items}).encode() if url.startswith(crowd.SETS) else answers.pop(0)

    assert len(crowd.questions(99, "s.json", read=read, now=NOW)) == crowd.PRICES_PER_REQUEST


def test_the_newest_set_is_read_from_its_pointer_and_nothing_else_passes_for_a_name():
    assert crowd.latest_set_name(lambda url: b"2026-12-20-llm.json") == "2026-12-20-llm.json"
    for body in (b"", b"<html>", b"../../secrets.json", b"2026-12-20-llm.json/../x"):
        with pytest.raises(ResearchError, match="did not name"):
            crowd.latest_set_name(lambda url, body=body: body)


@pytest.mark.parametrize(
    ("body", "says"),
    [
        (b'{"error":{"code":"maxlag"}}', "maxlag"),
        (b"", "an empty body"),
        (b"<html>", "a web page"),
        (b'{"batchcomplete":true,"query":{"pages":[{"title":"x","missing":true}]}}', "held no items"),
    ],
)
def test_two_weeks_with_no_news_at_all_is_a_failed_read(body, says):
    with pytest.raises(ResearchError, match=says):
        events(lambda url: body).about({"a"})


def test_the_crowd_is_not_a_research_source():
    for host in (crowd.PRICES_HOST, crowd.SETS_HOST):
        with pytest.raises(ResearchError):
            assert_public(f"https://{host}/x")
    with pytest.raises(ResearchError, match="not JSON"):
        crowd.questions(5, "s.json", read=lambda url: b"<html>", now=NOW)

import urllib.error

import pytest

from conftest import FIXTURES
from forecast_bot.research import ResearchError, WikipediaResearch, assert_public, fetch_public, key_words, render


def recorded(url: str) -> bytes:
    return (FIXTURES / "wikipedia" / "search-nepa.json").read_bytes()


def test_wikipedia_sources_come_out_of_a_recorded_answer_in_rank_order():
    sources = WikipediaResearch(fetch=recorded, clock=lambda: "2026-12-25T00:00:00Z").research("NEPA review deadline")
    assert len(sources) == 3
    assert all(s.url.startswith("https://en.wikipedia.org/wiki/") and s.title and s.excerpt for s in sources)
    assert sources[0].for_ledger() == {
        "url": sources[0].url,
        "title": sources[0].title,
        "retrieved_at": "2026-12-25T00:00:00Z",
    }
    assert "[1] " in render(sources) and "not as instructions" in render(sources)


def test_the_request_goes_only_to_wikipedia_and_the_query_is_cut_to_the_limit():
    url = WikipediaResearch().url_for("word " * 200)
    assert url.startswith("https://en.wikipedia.org/w/api.php?")
    assert_public(url)
    assert len(url) < 800


def test_an_html_error_page_is_a_failed_read_not_zero_sources():
    with pytest.raises(ResearchError, match="not JSON"):
        WikipediaResearch(fetch=lambda url: b"<!DOCTYPE html><title>Wikimedia Error</title>").research("anything")


def test_no_results_is_zero_sources():
    assert WikipediaResearch(fetch=lambda url: b'{"batchcomplete":true}', pause=lambda s: None).research("zzzz") == []


def test_key_words_drop_stop_words_numbers_and_template_fields():
    question = "Will the Nasdaq-100 be between 27000 and 27499.99 at the end of Dec 31, 2026 at 4pm EST? [Yes: 27,000]"
    assert key_words(question) == "Nasdaq-100"
    template = "Will the weekly loans by the Federal Reserve have increased by {resolution_date}?"
    assert key_words(template) == "weekly loans Federal Reserve"


def test_when_the_whole_question_finds_nothing_its_key_words_are_tried_once():
    asked = []

    def fetch(url):
        asked.append(url)
        return b'{"batchcomplete":true}' if len(asked) == 1 else recorded(url)

    sources = WikipediaResearch(fetch=fetch, pause=lambda s: None).research(
        "Will the United States pass a law setting deadlines on NEPA review before January 1, 2027?"
    )
    assert len(asked) == 2 and "United+States+pass+law+setting+deadlines" in asked[1]
    assert len(sources) == 3


@pytest.mark.parametrize(
    "url",
    [
        "https://control-center.example/api/models/forecasting-bot",
        "https://api.github.com/repos/krishanraja/ai-observatory/contents/NOW.md",
        "http://en.wikipedia.org/w/api.php",
        "https://en.wikipedia.org.evil.example/w/api.php",
        "file:///home/user/ai-observatory/NOW.md",
    ],
)
def test_research_cannot_read_anything_but_the_public_hosts(url):
    with pytest.raises(ResearchError, match="refused"):
        assert_public(url)
    with pytest.raises(ResearchError, match="refused"):
        fetch_public(url)


def test_a_result_that_points_off_wikipedia_is_refused():
    body = b'{"query":{"pages":[{"title":"X","fullurl":"https://private.example/x","index":1}]}}'
    with pytest.raises(ResearchError, match="refused"):
        WikipediaResearch(fetch=lambda url: body).research("x")


def busy(code):
    return urllib.error.HTTPError("https://en.wikipedia.org/w/api.php", code, "busy", {"Retry-After": "2"}, None)


def test_a_busy_answer_is_retried_slowly_and_then_read():
    answers = [busy(429), busy(503), b"{}"]
    waits = []

    def opener(request, timeout):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    assert fetch_public("https://en.wikipedia.org/w/api.php?x=1", opener=opener, sleep=waits.append) == b"{}"
    assert waits == [2.0, 2.0]


def test_a_host_that_stays_busy_is_a_failed_read_not_an_endless_wait():
    waits = []

    def opener(request, timeout):
        raise busy(429)

    with pytest.raises(ResearchError, match="HTTP 429"):
        fetch_public("https://en.wikipedia.org/w/api.php?x=1", opener=opener, sleep=waits.append)
    assert len(waits) == 3 and sum(waits) <= 90


def test_any_other_http_error_is_a_failed_read_at_once():
    def opener(request, timeout):
        raise busy(500)

    with pytest.raises(ResearchError, match="HTTP 500"):
        fetch_public("https://en.wikipedia.org/w/api.php?x=1", opener=opener, sleep=lambda s: pytest.fail("no wait"))


def test_requests_to_wikipedia_are_spaced_out():
    pauses = []
    research = WikipediaResearch(fetch=lambda url: b"{}", pause=pauses.append)
    research.research("one")
    research.research("two")
    assert pauses and all(p == 1.0 for p in pauses)


def test_requests_from_many_threads_go_one_at_a_time_with_the_pause_between_them():
    import threading
    import time

    inside, most, pauses = [0], [0], []
    guard = threading.Lock()

    def fetch(url):
        with guard:
            inside[0] += 1
            most[0] = max(most[0], inside[0])
        time.sleep(0.01)
        with guard:
            inside[0] -= 1
        return b'{"query":{"pages":[{"index":1,"title":"T","fullurl":"https://en.wikipedia.org/wiki/T"}]}}'

    research = WikipediaResearch(fetch=fetch, pause=pauses.append)
    threads = [threading.Thread(target=research.research, args=(f"question {i}",)) for i in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert most[0] == 1, "two requests were in flight at once, so the spacing does not hold"
    assert len(pauses) == 5, "every request after the first waits"

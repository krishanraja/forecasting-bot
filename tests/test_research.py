import http.client
import urllib.error

import pytest

from conftest import FIXTURES
from forecast_bot.research import (
    SECONDS_BETWEEN_REQUESTS,
    ResearchError,
    WikipediaResearch,
    assert_public,
    fetch_public,
    key_words,
    render,
)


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
    assert len(waits) == 4 and sum(waits) <= 120


def test_a_host_that_asks_for_a_longer_wait_than_a_run_can_give_is_not_asked_again_early():
    def opener(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 429, "busy", {"Retry-After": "3600"}, None)

    with pytest.raises(ResearchError, match="HTTP 429"):
        fetch_public("https://en.wikipedia.org/w/api.php?x=1", opener=opener, sleep=lambda s: pytest.fail("no wait"))


def test_a_wait_written_as_a_date_is_understood():
    from datetime import UTC, datetime, timedelta
    from email.utils import format_datetime

    when = format_datetime(datetime.now(UTC) + timedelta(seconds=30), usegmt=True)
    waits = []

    def opener(request, timeout):
        if waits:
            return b"{}"
        raise urllib.error.HTTPError(request.full_url, 503, "busy", {"Retry-After": when}, None)

    assert fetch_public("https://en.wikipedia.org/w/api.php?x=1", opener=opener, sleep=waits.append) == b"{}"
    assert len(waits) == 1 and 25 <= waits[0] <= 30


@pytest.mark.parametrize("fault", [ConnectionResetError(), TimeoutError(), http.client.IncompleteRead(b"{")])
def test_a_connection_that_drops_is_a_failed_read(fault):
    def opener(request, timeout):
        raise fault

    with pytest.raises(ResearchError, match="could not be read"):
        fetch_public("https://en.wikipedia.org/w/api.php?x=1", opener=opener, sleep=lambda s: None)


@pytest.mark.parametrize(
    ("body", "says"),
    [
        (b'{"error":{"code":"cirrussearch-too-busy-error","info":"private words"}}', "cirrussearch-too-busy-error"),
        (b'{"errors":[{"code":"ratelimited","text":"private words"}],"batchcomplete":true}', "ratelimited"),
        (b'{"error":"private words"}', "no code given"),
        (b"", "an empty body"),
        (b"  \n", "an empty body"),
        (b"<!DOCTYPE html><title>Just a moment...</title>", "a web page"),
        (b"{}", "a shape this code does not know"),
        (b"[]", "a shape this code does not know"),
        (b'{"query":[]}'.replace(b"[]", b"[1]"), "a shape this code does not know"),
    ],
)
def test_an_error_inside_a_200_answer_is_an_error_and_never_zero_sources(body, says):
    """Seen live on 2026-12-28: Wikipedia's search answered 200 with cirrussearch-too-busy-error."""
    with pytest.raises(ResearchError, match=says) as caught:
        WikipediaResearch(fetch=lambda url: body, pause=lambda s: None).research("anything")
    assert "private words" not in str(caught.value)


def test_any_other_http_error_is_a_failed_read_at_once():
    def opener(request, timeout):
        raise busy(500)

    with pytest.raises(ResearchError, match="HTTP 500"):
        fetch_public("https://en.wikipedia.org/w/api.php?x=1", opener=opener, sleep=lambda s: pytest.fail("no wait"))


def test_requests_to_wikipedia_are_spaced_out():
    pauses = []
    research = WikipediaResearch(fetch=lambda url: b'{"batchcomplete":true}', pause=pauses.append)
    research.research("one")
    research.research("two")
    assert pauses and all(p == SECONDS_BETWEEN_REQUESTS >= 1.0 for p in pauses)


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


class _Network(__import__("urllib.request").request.HTTPSHandler):
    """Stands in for the network under the real opener: each URL answers what the table says. No socket."""

    def __init__(self, table):
        super().__init__()
        self.table, self.asked = table, []

    def https_open(self, request):
        import email
        import io
        import urllib.response

        self.asked.append(request.full_url)
        status, location, body = self.table[request.full_url]
        headers = email.message_from_string(f"Location: {location}\n\n" if location else "\n")
        answer = urllib.response.addinfourl(io.BytesIO(body), headers, request.full_url, status)
        answer.msg = "Found" if location else "OK"
        return answer


START = "https://en.wikipedia.org/w/api.php?x=1"


def _fetch_through(monkeypatch, table):
    """fetch_public exactly as a run calls it, with only the network underneath swapped out."""
    from forecast_bot import research

    network = _Network(table)
    monkeypatch.setattr(research, "_OPENER", research.build_opener(network))
    return network, lambda url: fetch_public(url, sleep=lambda s: None)


@pytest.mark.parametrize(
    "elsewhere",
    [
        "https://private.example/secret",
        "https://en.wikipedia.org.evil.example/w/api.php",
        "http://en.wikipedia.org/w/api.php?x=1",
        "https://control-center.example/api/models/forecasting-bot",
    ],
)
@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_off_the_allowed_host_is_refused_and_never_followed(monkeypatch, elsewhere, status):
    network, fetch = _fetch_through(
        monkeypatch, {START: (status, elsewhere, b""), elsewhere: (200, None, b"private text")}
    )
    with pytest.raises(ResearchError, match="refused"):
        fetch(START)
    assert network.asked == [START], "the second request must never be made"


def test_a_redirect_that_stays_on_the_allowed_host_is_followed(monkeypatch):
    onward = "https://en.wikipedia.org/w/api.php?x=2"
    network, fetch = _fetch_through(monkeypatch, {START: (302, onward, b""), onward: (200, None, b"{}")})
    assert fetch(START) == b"{}" and network.asked == [START, onward]


def test_the_opener_every_research_read_uses_is_the_one_that_checks_redirects():
    import urllib.request

    from forecast_bot import research

    redirectors = [h for h in research._OPENER.handlers if isinstance(h, urllib.request.HTTPRedirectHandler)]
    assert [type(h) for h in redirectors] == [research._PublicRedirectsOnly]

import pytest

from conftest import FIXTURES
from forecast_bot.research import ResearchError, WikipediaResearch, assert_public, fetch_public, render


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
    assert WikipediaResearch(fetch=lambda url: b'{"batchcomplete":true}').research("zzzz") == []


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

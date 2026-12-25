"""The check that stops two real runs forking the ledger. Real git, local directories, no network."""

import subprocess

import pytest

from forecast_bot.ledger import ForecastEntry, Ledger
from forecast_bot.pending import LedgerPendingError, refuse_if_pending

LEDGER = "ledger/forecasts.jsonl"
SOURCE = {"url": "https://en.wikipedia.org/wiki/Example", "title": "Example", "retrieved_at": "2026-12-25T00:00:00Z"}


def git(cwd, *args):
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


def add_forecast(repo, question_id):
    Ledger(repo / LEDGER).append_forecast(
        ForecastEntry(
            platform="metaculus",
            question_id=question_id,
            question_text_sha256="h",
            probability=0.4,
            model="m",
            sources=[SOURCE],
            created_at="2026-12-25T00:00:00Z",
            method_version="method-v1",
            dry_run=False,
            run_id="r",
        )
    )
    git(repo, "add", LEDGER)
    git(repo, "commit", "-m", f"forecast {question_id}")


@pytest.fixture
def repo(tmp_path):
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(origin)], check=True, capture_output=True)
    work = tmp_path / "work"
    subprocess.run(["git", "clone", str(origin), str(work)], check=True, capture_output=True)
    git(work, "checkout", "-b", "main")
    (work / "README.md").write_text("x")
    git(work, "add", "README.md")
    git(work, "commit", "-m", "first")
    add_forecast(work, "q1")
    git(work, "push", "origin", "main")
    return work


def check(repo, current="main", default="main"):
    return refuse_if_pending(repo, default_branch=default, current_branch=current, ledger_path=LEDGER)


def test_a_clean_default_branch_may_run(repo):
    assert check(repo) == 0


def test_a_real_run_from_another_branch_is_refused(repo):
    with pytest.raises(LedgerPendingError, match="starts from main only"):
        check(repo, current="claude/something")


def test_no_default_branch_name_is_refused(repo):
    with pytest.raises(LedgerPendingError, match="DEFAULT_BRANCH is not set"):
        check(repo, current="", default="")


def test_an_earlier_runs_unmerged_ledger_lines_refuse_the_next_run(repo):
    git(repo, "checkout", "-b", "ledger/run-1")
    add_forecast(repo, "q2")
    git(repo, "push", "origin", "ledger/run-1")
    git(repo, "checkout", "main")
    with pytest.raises(LedgerPendingError, match="ledger/run-1 holds ledger lines that are not on main yet"):
        check(repo)


def test_once_the_earlier_runs_lines_are_merged_the_next_run_may_start(repo):
    git(repo, "checkout", "-b", "ledger/run-1")
    add_forecast(repo, "q2")
    git(repo, "push", "origin", "ledger/run-1")
    git(repo, "checkout", "main")
    git(repo, "merge", "--ff-only", "ledger/run-1")
    git(repo, "push", "origin", "main")
    assert check(repo) == 1, "the merged branch is still there and is checked, and it adds nothing"


def test_a_default_branch_that_moved_since_the_run_started_is_refused(repo, tmp_path):
    other = tmp_path / "other"
    subprocess.run(["git", "clone", str(tmp_path / "origin.git"), str(other)], check=True, capture_output=True)
    add_forecast(other, "q9")
    git(other, "push", "origin", "main")
    with pytest.raises(LedgerPendingError, match="has moved since this run was started"):
        check(repo)


def test_a_remote_that_cannot_be_read_refuses_the_run(repo):
    git(repo, "remote", "set-url", "origin", str(repo / "no-such-remote.git"))
    with pytest.raises(LedgerPendingError, match="could not be checked"):
        check(repo)

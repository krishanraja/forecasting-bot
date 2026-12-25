"""The check a real run makes before it starts: could this run fork the ledger?

A real run extends the ledger of the commit it was started from, and its new lines reach the default branch
through a pull request (branch `ledger/run-<id>`). If a second real run started before that pull request
merged, both runs would extend the same last line and one set of lines could not be kept. So a real run is
refused unless all of these hold:

- it was started from the default branch;
- the default branch has not moved since it was started;
- every `ledger/run-*` branch on the remote holds a ledger that is already, byte for byte, the start of the
  default branch's ledger (that is, it has merged or added nothing).

Only git is used, read-only, against the repository's own remote. A fetch that fails refuses the run.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from .guardrails import GuardrailError
from .ledger import Ledger, LedgerError

PENDING_GLOB = "ledger/run-*"


class LedgerPendingError(GuardrailError):
    pass


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=False)  # noqa: S603, S607


def _need(repo: Path, *args: str) -> bytes:
    done = _git(repo, *args)
    if done.returncode != 0:
        raise LedgerPendingError(f"git {args[0]} failed, so the ledger could not be checked; nothing was run")
    return done.stdout


def refuse_if_pending(
    repo: str | Path, *, default_branch: str, current_branch: str, ledger_path: str, remote: str = "origin"
) -> int:
    """Raises LedgerPendingError when a real run could fork the ledger. Returns the pending branches checked."""
    repo = Path(repo)
    if not default_branch:
        raise LedgerPendingError("DEFAULT_BRANCH is not set, so the ledger could not be checked; nothing was run")
    if current_branch != default_branch:
        raise LedgerPendingError(f"a real run starts from {default_branch} only, not from {current_branch}")
    _need(
        repo,
        "fetch",
        "--quiet",
        "--prune",
        remote,
        f"+refs/heads/{default_branch}:refs/remotes/{remote}/{default_branch}",
        f"+refs/heads/{PENDING_GLOB}:refs/remotes/{remote}/{PENDING_GLOB}",
    )
    head = _need(repo, "rev-parse", "HEAD").strip()
    tip = _need(repo, "rev-parse", f"refs/remotes/{remote}/{default_branch}").strip()
    if head != tip:
        raise LedgerPendingError(f"{default_branch} has moved since this run was started; start it again")
    refs = _need(repo, "for-each-ref", "--format=%(refname)", f"refs/remotes/{remote}/{PENDING_GLOB}").decode().split()
    ledger = Ledger(repo / ledger_path)
    with tempfile.TemporaryDirectory() as scratch:
        for ref in refs:
            shown = _git(repo, "show", f"{ref}:{ledger_path}")
            pending = Path(scratch) / "pending.jsonl"
            pending.write_bytes(shown.stdout if shown.returncode == 0 else b"")
            try:
                ledger.check_extends(pending)
            except LedgerError as error:
                branch = ref.removeprefix(f"refs/remotes/{remote}/")
                raise LedgerPendingError(
                    f"branch {branch} holds ledger lines that are not on {default_branch} yet. Merge its pull "
                    f"request first, then start this run again"
                ) from error
    return len(refs)

"""Where `forecast-bot` starts. `read-daily` is sent to daily.py before anything else is loaded.

The daily reading runs on a schedule, so it must be unable to post, spend or write the ledger, not merely careful.
It never loads the code that can: tests/test_daily.py starts it in a fresh process and reads what was loaded.
"""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    given = sys.argv[1:] if argv is None else argv
    if given[:1] == ["read-daily"]:
        from . import daily

        return daily.main(given[1:])
    from . import cli

    return cli.main(given)

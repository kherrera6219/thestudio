"""Write the list of error codes into ``docs/ERROR_CODES.md`` from ``shared_runtime/api_errors.py``.

Usage::

    python scripts/generate_error_codes.py          # rewrite the list
    python scripts/generate_error_codes.py --check  # fail if the document is behind
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from shared_runtime import api_errors  # noqa: E402

DOCUMENT = ROOT / "docs" / "ERROR_CODES.md"
START, END = "<!-- error-codes:start -->", "<!-- error-codes:end -->"


def updated(text: str) -> str:
    """The document with the list as it is in the code."""
    before, start, rest = text.partition(START)
    _, end, after = rest.partition(END)
    if not start or not end:
        raise SystemExit(f"{DOCUMENT.name} has lost its {START} and {END} marks")
    return f"{before}{START}\n\n{api_errors.codes_table()}\n\n{END}{after}"


def main(argv: list[str] | None = None) -> int:
    """Rewrite the document, or compare it with ``--check``."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    check = parser.parse_args(argv).check
    now = DOCUMENT.read_text("utf-8")
    wanted = updated(now)
    if check and now != wanted:
        print("docs/ERROR_CODES.md is behind: run python scripts/generate_error_codes.py")
        return 1
    if not check:
        DOCUMENT.write_text(wanted, "utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

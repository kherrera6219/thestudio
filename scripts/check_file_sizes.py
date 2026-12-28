#!/usr/bin/env python3
"""Refuse a source file of more than 600 lines that has no stated reason.

    python scripts/check_file_sizes.py

It reads every Python, TypeScript, JavaScript and CSS file that git knows, without the tests
and the archive. The reasons are in file-size-exceptions.toml. A reason for a file that does
not need one any more is refused too, so the list stays true.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCEPTIONS = "file-size-exceptions.toml"
LIMIT = 600
SOURCE = re.compile(r"\.(?:py|tsx?|[cm]?js|css)$")
# A test file is a list of cases: a long one is easy to read and nothing depends on it.
SKIPPED = re.compile(r"(?:^|/)(?:tests?|e2e|archive)/|\.(?:test|spec)\.")


def problems(sizes: dict[str, int], reasons: dict[str, str]) -> list[str]:
    """What is wrong, given the lines of each file and the reasons for the long ones."""
    found = [
        f"{name} has {lines} lines, more than {LIMIT}. Split it where it has parts; if it has "
        f"none, give the reason in {EXCEPTIONS}"
        for name, lines in sorted(sizes.items())
        if lines > LIMIT and name not in reasons
    ]
    for name, reason in reasons.items():
        if not reason.strip():
            found.append(f"{EXCEPTIONS}: {name} has no reason")
        if sizes.get(name, 0) <= LIMIT:
            found.append(f"{EXCEPTIONS}: {name} is short or gone; take it off the list")
    return found


def read_reasons(root: Path = ROOT) -> dict[str, str]:
    groups = tomllib.loads((root / EXCEPTIONS).read_text(encoding="utf-8"))
    return {name: str(reason) for group in groups.values() for name, reason in group.items()}


def read_sizes(root: Path = ROOT) -> dict[str, int]:
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True)
    sizes = {}
    for name in listed.stdout.decode("utf-8").split("\0"):
        path = root / name
        if SOURCE.search(name) and not SKIPPED.search(name) and path.is_file():
            sizes[name] = len(path.read_bytes().splitlines())
    return sizes


def main() -> int:
    sizes = read_sizes()
    found = problems(sizes, read_reasons())
    for problem in found:
        print(problem, file=sys.stderr)
    if not found:
        print(f"{len(sizes)} source files, none longer than {LIMIT} lines without a reason")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())

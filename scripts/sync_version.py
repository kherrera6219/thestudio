#!/usr/bin/env python3
"""Keeps theStudio's version number the same everywhere.

``[project] version`` in pyproject.toml is the source. Every other place that needs the
number is listed in ``TARGETS``.

    python scripts/sync_version.py --set 2.5.0        # new version, everywhere
    python scripts/sync_version.py                    # copy pyproject.toml's version
    python scripts/sync_version.py --check            # fail when a place differs (CI)
    python scripts/sync_version.py --check --tag v2.5.0   # and the release tag must match

The OpenAPI files hold the version too, but are exported from the services, so they are
checked here and written by ``scripts/export_openapi.py``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final

ROOT = Path(__file__).resolve().parents[1]
SOURCE: Final[str] = "pyproject.toml"

# The versions the desktop app accepts for an image tag (electron/factory-stack.ts).
_VERSION_RE: Final = re.compile(r"\d+\.\d+\.\d+(-[0-9A-Za-z.]+)?")
_SOURCE_RE: Final = re.compile(r'(?m)^(?P<before>version = ")(?P<version>[^"]*)(?=")')

# file -> (pattern, how many times it must be found). ``before`` is kept as it is.
TARGETS: Final[dict[str, tuple[re.Pattern[str], int]]] = {
    "shared_runtime/version.py": (
        re.compile(r'(?m)^(?P<before>VERSION: Final\[str\] = ")(?P<version>[^"]*)(?=")'),
        1,
    ),
    "apps/mission-control/package.json": (
        re.compile(r'(?m)^(?P<before>  "version": ")(?P<version>[^"]*)(?=")'),
        1,
    ),
    # Once for the file and once for the root package; dependencies have other names.
    "apps/mission-control/package-lock.json": (
        re.compile(
            r'(?m)^(?P<before> +"name": "mission-control",\r?\n +"version": ")'
            r'(?P<version>[^"]*)(?=")'
        ),
        2,
    ),
    "deploy/docker-compose.yaml": (
        re.compile(r'(?m)^(?P<before> +APP_VERSION: ")(?P<version>[^"]*)(?=")'),
        1,
    ),
}
OPENAPI: Final[tuple[str, ...]] = (
    "docs/openapi/api-gateway.v1.json",
    "docs/openapi/orchestrator.v1.json",
)


def _read(path: Path) -> str:
    # newline="" keeps the file's own line endings when it is written back.
    with path.open(encoding="utf-8", newline="") as handle:
        return handle.read()


def _write(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def _replace(path: Path, pattern: re.Pattern[str], count: int, version: str) -> bool:
    """Write ``version`` at every match; True when the file changed."""
    before = _read(path)
    after, found = pattern.subn(lambda match: match["before"] + version, before)
    if found != count:
        raise SystemExit(f"{path}: expected {count} version line(s), found {found}")
    if after != before:
        _write(path, after)
    return after != before


def source_version(root: Path = ROOT) -> str:
    match = _SOURCE_RE.search(_read(root / SOURCE))
    if match is None or not _VERSION_RE.fullmatch(match["version"]):
        raise SystemExit(f"{SOURCE} has no version like 2.4.0")
    return match["version"]


def mismatches(root: Path = ROOT, *, tag: str | None = None) -> list[str]:
    """Every place that does not hold the version of pyproject.toml, in words."""
    version = source_version(root)
    problems: list[str] = []
    for name, (pattern, count) in TARGETS.items():
        found = [match["version"] for match in pattern.finditer(_read(root / name))]
        if found != [version] * count:
            problems.append(f"{name} has {', '.join(found) or 'no version'}, not {version}")
    for name in OPENAPI:
        exported = json.loads(_read(root / name))["info"]["version"]
        if exported != version:
            problems.append(f"{name} has {exported}, not {version}")
    if tag is not None and tag != f"v{version}":
        problems.append(f"the release tag is {tag}, not v{version}")
    return problems


def sync(root: Path = ROOT, *, version: str | None = None) -> list[str]:
    """Write the version everywhere; returns the files that changed."""
    changed: list[str] = []
    if version is not None:
        if not _VERSION_RE.fullmatch(version):
            raise SystemExit(f"{version} is not a version like 2.4.0")
        if _replace(root / SOURCE, _SOURCE_RE, 1, version):
            changed.append(SOURCE)
    wanted = source_version(root)
    for name, (pattern, count) in TARGETS.items():
        if _replace(root / name, pattern, count, wanted):
            changed.append(name)
    return changed


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Keep theStudio's version the same everywhere.")
    parser.add_argument("--check", action="store_true", help="only report differences")
    parser.add_argument("--tag", help="with --check: the release tag that must match")
    parser.add_argument("--set", dest="version", metavar="X.Y.Z", help="the new version")
    args = parser.parse_args(argv)
    if args.check and args.version:
        parser.error("--check and --set do not go together")
    if args.tag and not args.check:
        parser.error("--tag needs --check")

    if args.check:
        problems = mismatches(tag=args.tag)
        for problem in problems:
            print(f"version mismatch: {problem}", file=sys.stderr)
        if problems:
            print(
                "Run `python scripts/sync_version.py`, then `python scripts/export_openapi.py`.",
                file=sys.stderr,
            )
            return 1
        print(f"Version {source_version()} everywhere")
        return 0

    for name in sync(version=args.version):
        print(f"updated {name}")
    print(f"Version {source_version()}. Next:")
    print("  python scripts/export_openapi.py")
    print("  cd apps/mission-control && npm run gen:api")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

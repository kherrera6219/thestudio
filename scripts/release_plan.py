"""Decide what a release tag may publish, before anything is built and again before it is published.

``v2.5.0`` is a finished version, ``v2.5.0-rc.1`` a release candidate to try out. A candidate is
a pre-release on GitHub and gets its own image tag. It never becomes the newest release, never
moves the image tag ``latest`` and never carries the update notice, so nobody is offered it.

A repair of an older version (v2.4.1 after v2.5.0) is a full release, but not the newest one.

    gh api --paginate --slurp repos/OWNER/REPO/releases > releases.json
    python scripts/release_plan.py v2.5.0 --releases releases.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

_TAG: Final = re.compile(r"v(\d+)\.(\d+)\.(\d+)(?:-rc\.([1-9]\d*))?")


class PlanError(ValueError):
    """The tag must not be released. The text says why."""


@dataclass(frozen=True)
class Plan:
    tag: str
    prerelease: bool
    newest: bool
    """The newest finished version: GitHub's "latest", the image tag ``latest``, the notice."""

    @property
    def version(self) -> str:
        return self.tag[1:]

    @property
    def image_tags(self) -> list[str]:
        return [self.tag, "latest"] if self.newest else [self.tag]


def _parts(tag: str) -> tuple[tuple[int, int, int], int | None] | None:
    """The version and, for a candidate, its number."""
    match = _TAG.fullmatch(tag)
    if match is None:
        return None
    major, minor, patch, candidate = match.groups()
    return (int(major), int(minor), int(patch)), int(candidate) if candidate else None


def plan(tag: str, releases: Iterable[dict[str, Any]]) -> Plan:
    wanted = _parts(tag)
    if wanted is None:
        raise PlanError(f"{tag} is neither a version like v2.5.0 nor a candidate like v2.5.0-rc.1")
    version, candidate = wanted
    published = [str(release["tag_name"]) for release in releases if not release["draft"]]
    if tag in published:
        raise PlanError(
            f"{tag} is already published; a release never changes, so use a new version"
        )
    finished = [parts[0] for name in published if (parts := _parts(name)) and parts[1] is None]
    if candidate is not None and version in finished:
        raise PlanError(f"{tag} comes too late: {tag.split('-')[0]} is already published")
    newest = candidate is None and all(version > other for other in finished)
    return Plan(tag=tag, prerelease=candidate is not None, newest=newest)


def read_releases(text: str) -> list[dict[str, Any]]:
    """The answer of ``gh api --paginate --slurp``: a list of pages."""
    pages = json.loads(text)
    return [release for page in pages for release in (page if isinstance(page, list) else [page])]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Decide what a release tag may publish.")
    parser.add_argument("tag")
    parser.add_argument("--releases", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        decided = plan(args.tag, read_releases(args.releases.read_text(encoding="utf-8")))
    except PlanError as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1
    kind = "a release candidate" if decided.prerelease else "a release"
    print(f"{decided.tag} is {kind}{' and the newest version' if decided.newest else ''}")
    print(f"image tags: {', '.join(decided.image_tags)}")
    if output := os.environ.get("GITHUB_OUTPUT"):
        with Path(output).open("a", encoding="utf-8") as handle:
            handle.write(
                f"version={decided.version}\nprerelease={json.dumps(decided.prerelease)}\n"
                f"newest={json.dumps(decided.newest)}\n"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

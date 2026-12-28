"""Write down what proves a release: which check passed for which control, and the exact files.

The release workflow runs this just before it publishes, and adds the file to the release. It
stops the release when a check that a control rests on did not run or did not pass.

    python scripts/release_evidence.py v2.5.0 --repository o/r --run 123 --files release \\
        --manifest deploy/image-manifest.json --out release/release-evidence-2.5.0.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# For each control: what it says, and the jobs of the release workflow that show it. A job of a
# called workflow has the caller's name in front; a matrix job counts with all its parts.
CONTROLS: dict[str, tuple[str, tuple[str, ...]]] = {
    "access": (
        "Every route refuses a caller without the right key or role",
        ("Tests / Lint and Test", "Staging Live Stack Gate / API Security Scan"),
    ),
    "change": (
        "Only a signed tag on main is released, after every test, and the installer was tried",
        (
            "Staging Validation",
            "Tests / Lint and Test",
            "Tests / Windows Desktop & Electron Build",
            "Test the Windows Installer / Install, Start, Update and Uninstall",
        ),
    ),
    "vulnerabilities": (
        "Code, packages, images and the git history were scanned",
        (
            "Security / Python Dependency and SAST",
            "Security / Container and Filesystem Scan",
            "Security / Secret Scan",
            "Security / Node Audit",
            "Build, Scan and Sign Images",
        ),
    ),
    "contents": (
        "The parts of the software and its AI models are listed",
        ("Tests / SBOM", "Tests / Agent Model Inventory", "List the Images of this Release"),
    ),
    "delivery": (
        "A film goes from idea to delivery on the whole stack, with its checks and approval",
        ("Staging Live Stack Gate / Sample Film On The Full Stack",),
    ),
    "spending": (
        "Reservations made at the same time never pass a spending cap",
        ("Staging Live Stack Gate / Spend Caps Under Load",),
    ),
    "recovery": (
        "The stack comes back after an outage, and work that broke off is not lost",
        ("Staging Live Stack Gate / Non-Skippable Live Stack Gate", "Tests / Lint and Test"),
    ),
}
# What no machine can show. The file says so, so that nobody takes it for a full audit.
NOT_COVERED = (
    "The studio's containers on a real Windows PC (docs/WINDOWS_RELEASE_CHECKLIST.md)",
    "Films made with paid AI providers",
    "Use with a screen reader, by new users, and the legal review (docs/OUTSIDE_PROOF.md)",
)


class EvidenceError(RuntimeError):
    """Stops the release. The text says why."""


def _run_jobs(repository: str, run: str) -> list[dict[str, Any]]:
    path = f"repos/{repository}/actions/runs/{run}/jobs?per_page=100"
    done = subprocess.run(
        ["gh", "api", "--paginate", "--slurp", path], capture_output=True, text=True, check=False
    )
    if done.returncode != 0:
        raise EvidenceError(f"the jobs of the run can't be read: {done.stderr.strip()[-400:]}")
    return [job for page in json.loads(done.stdout) for job in page["jobs"]]


def _parts(name: str, jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The job of that name, or every part of a matrix: ``name (part)``."""
    return [j for j in jobs if j["name"] == name or j["name"].startswith(f"{name} (")]


def _proof(name: str, jobs: list[dict[str, Any]]) -> list[dict[str, str]]:
    found = _parts(name, jobs)
    if not found:
        raise EvidenceError(f"'{name}' did not run")
    failed = [j["name"] for j in found if j["conclusion"] != "success"]
    if failed:
        raise EvidenceError(f"did not pass: {', '.join(failed)}")
    return [{"check": j["name"], "at": j["completed_at"], "log": j["html_url"]} for j in found]


def evidence(
    tag: str, commit: str, jobs: list[dict[str, Any]], manifest: Path, folder: Path
) -> dict[str, Any]:
    """The record of one release. Raises ``EvidenceError`` when a control has no proof."""
    images = json.loads(manifest.read_text(encoding="utf-8"))
    if images["version"] != tag.removeprefix("v"):
        raise EvidenceError(f"the list of images is for {images['version']}")
    return {
        "format": 1,
        "release": tag,
        "commit": commit,
        "written_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "controls": {
            control: {"says": says, "shown_by": [p for name in names for p in _proof(name, jobs)]}
            for control, (says, names) in CONTROLS.items()
        },
        "files": {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(folder.iterdir())
        },
        "images": {
            f"{one['service']}": f"{one['image']}@{one['digest']}" for one in images["images"]
        },
        "not_covered": list(NOT_COVERED),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the evidence of a release.")
    parser.add_argument("tag")
    parser.add_argument("--repository", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--files", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        jobs = _run_jobs(args.repository, args.run)
        record = evidence(args.tag, args.commit, jobs, args.manifest, args.files)
    except EvidenceError as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1
    args.out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"{len(record['controls'])} controls have proof in {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

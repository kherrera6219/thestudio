"""The evidence of a release names real checks, and a missing or failed one stops the release."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import release_evidence as subject

WORKFLOWS = ROOT / ".github" / "workflows"


def _job_names() -> list[str]:
    """Every job of the release workflow, as GitHub names them in a run."""
    release = yaml.safe_load((WORKFLOWS / "release.yml").read_text("utf-8"))["jobs"]
    names = []
    for key, job in release.items():
        name = job.get("name", key)
        if "uses" not in job:
            names.append(f"{name} (one)" if "strategy" in job else name)
            continue
        called = yaml.safe_load((WORKFLOWS / Path(job["uses"]).name).read_text("utf-8"))["jobs"]
        for inner_key, inner in called.items():
            title = re.sub(r"\$\{\{.*?\}\}", "3.15", inner.get("name", inner_key))
            part = " (one)" if "strategy" in inner and title == inner.get("name") else ""
            names.append(f"{name} / {title}{part}")
    return names


def _jobs(**conclusions: str) -> list[dict[str, Any]]:
    return [
        {
            "name": name,
            "conclusion": conclusions.get(name, "success"),
            "completed_at": "2027-01-01T00:00:00Z",
            "html_url": "https://github.com/o/r/actions/runs/1/job/2",
        }
        for name in _job_names()
    ]


@pytest.fixture
def made(tmp_path) -> tuple[Path, Path]:
    folder = tmp_path / "release"
    folder.mkdir()
    (folder / "setup.exe").write_bytes(b"installer")
    manifest = tmp_path / "images.json"
    image = {"service": "redis", "image": "redis", "digest": "sha256:" + "a" * 64}
    manifest.write_text(json.dumps({"version": "2.5.0", "images": [image]}))
    return manifest, folder


def test_every_control_is_shown_by_a_check_that_exists(made) -> None:
    record = subject.evidence("v2.5.0", "abc", _jobs(), *made)
    assert record["controls"].keys() == subject.CONTROLS.keys()
    assert all(control["shown_by"] for control in record["controls"].values())
    assert record["files"] == {"setup.exe": hashlib.sha256(b"installer").hexdigest()}
    assert record["images"] == {"redis": "redis@sha256:" + "a" * 64}
    assert record["not_covered"]


@pytest.mark.parametrize("how", ["failure", "skipped", "cancelled"])
def test_a_check_that_did_not_pass_stops_the_release(made, how) -> None:
    with pytest.raises(subject.EvidenceError, match="did not pass: Security / Secret Scan"):
        subject.evidence("v2.5.0", "abc", _jobs(**{"Security / Secret Scan": how}), *made)


def test_a_check_that_did_not_run_stops_the_release(made) -> None:
    jobs = [job for job in _jobs() if job["name"] != "Tests / SBOM"]
    with pytest.raises(subject.EvidenceError, match="'Tests / SBOM' did not run"):
        subject.evidence("v2.5.0", "abc", jobs, *made)


def test_the_images_must_be_those_of_this_release(made) -> None:
    with pytest.raises(subject.EvidenceError, match=r"is for 2\.5\.0"):
        subject.evidence("v2.6.0", "abc", _jobs(), *made)


def test_the_command_writes_the_file_or_says_why_not(made, tmp_path, monkeypatch, capsys) -> None:
    manifest, folder = made
    out = tmp_path / "evidence.json"
    line = ["v2.5.0", "--repository", "o/r", "--run", "1", "--commit", "abc"]
    line += ["--manifest", str(manifest), "--files", str(folder), "--out", str(out)]
    monkeypatch.setattr(subject, "_run_jobs", lambda *_: _jobs())
    assert subject.main(line) == 0
    assert json.loads(out.read_text())["release"] == "v2.5.0"
    out.unlink()
    monkeypatch.setattr(subject, "_run_jobs", lambda *_: [])
    assert subject.main(line) == 1
    assert "did not run" in capsys.readouterr().err and not out.exists()

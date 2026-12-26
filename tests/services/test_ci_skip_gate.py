"""A test that skips in CI for an unknown reason fails the run; a known one does not."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import ci_skip_gate
import pytest

HELPERS = Path(__file__).resolve().parent
UNKNOWN = "import pytest\ndef test_it():\n    pytest.skip('the tool went missing')\n"
WHOLE_FILE = "import pytest\npytest.skip('no such library', allow_module_level=True)\n"
KNOWN = "import pytest\ndef test_it():\n    pytest.skip('live media test: set STUDIO_LIVE_MEDIA_TESTS=1')\n"
EXPECTED_FAILURE = "import pytest\n@pytest.mark.xfail\ndef test_it():\n    assert False\n"
PASSES = "def test_other():\n    pass\n"


def _run(folder: Path, source: str, ci: str, *args: str) -> subprocess.CompletedProcess[str]:
    """Run pytest with only this plugin on a small folder of its own."""
    (folder / "pytest.ini").write_text("[pytest]\n")
    (folder / "test_sample.py").write_text(source)
    (folder / "test_passes.py").write_text(PASSES)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "COV_"))}
    env |= {"CI": ci, "PYTHONPATH": str(HELPERS)}
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "ci_skip_gate", *args, "."],
        cwd=folder,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=100,
    )


@pytest.mark.parametrize("workers", [(), ("-n", "2")], ids=["one process", "workers"])
@pytest.mark.parametrize(
    ("source", "said"),
    [(UNKNOWN, "the tool went missing"), (WHOLE_FILE, "no such library")],
    ids=["one test", "whole file"],
)
def test_an_unknown_skip_fails_the_ci_run(
    tmp_path: Path, source: str, said: str, workers: tuple[str, ...]
) -> None:
    run = _run(tmp_path, source, "true", *workers)
    assert run.returncode == 1, run.stdout
    assert "unexpected skipped tests" in run.stdout
    assert "test_sample.py" in run.stdout
    assert said in run.stdout


@pytest.mark.parametrize(
    ("source", "ci"),
    [(KNOWN, "true"), (EXPECTED_FAILURE, "true"), (UNKNOWN, "")],
    ids=["known reason", "expected failure", "not in CI"],
)
def test_other_runs_still_pass(tmp_path: Path, source: str, ci: str) -> None:
    run = _run(tmp_path, source, ci)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "unexpected skipped tests" not in run.stdout


@pytest.mark.parametrize("tool", ["ffmpeg is not installed", "no PostgreSQL available"])
def test_tools_that_ci_has_are_not_excused(tool: str) -> None:
    assert ci_skip_gate.unexpected(f"Skipped: {tool}")

"""Fail a CI run in which a test skipped for a reason nobody agreed to.

A skipped test looks like a passing one, so a tool that goes missing from the CI
machine would quietly switch off the tests that need it. With ``CI=true`` this
plugin (loaded by the root ``conftest.py``) names every skipped test whose reason
is not listed below and makes the run fail. On a developer's machine it does nothing.
"""

from __future__ import annotations

import os
import sys
from typing import Any

import pytest

# Reasons a test may skip in CI, each part of the message the test gives.
# "ffmpeg", "openssl", "c2pa-python" and PostgreSQL are left out on purpose:
# the CI machine has them, so a skip there means that the machine changed.
EXPECTED_SKIPS = [
    # Calls real media providers and costs money; run by hand with a key.
    "live media test: set STUDIO_LIVE_MEDIA_TESTS=1",
    # Need the whole stack running; live-stack-gate.yml starts it and runs them.
    "Live stack tests are opt-in; set LIVE_STACK_ENABLED=1",
    "Live sample film is opt-in; set LIVE_SAMPLE_FILM=1",
    "NOTHING WAS VERIFIED by this run",
]
if sys.platform != "win32":
    # The windows-scripts job runs these where PowerShell is always there.
    EXPECTED_SKIPS.append("PowerShell executable not available")

_OUTPUT_KEY = "unexpected_skips"


def unexpected(reason: str) -> bool:
    """Tell whether a skip with this reason should fail a CI run."""
    return not any(known in reason for known in EXPECTED_SKIPS)


class SkipGate:
    """Collect the unexpected skips of one run and fail it when there are any."""

    def __init__(self) -> None:
        self.found: dict[str, str] = {}

    def _note(self, report: pytest.TestReport | pytest.CollectReport) -> None:
        if not report.skipped or hasattr(report, "wasxfail"):
            return
        where = report.longrepr
        reason = str(where[2] if isinstance(where, tuple) else where)
        if unexpected(reason):
            self.found[report.nodeid] = reason

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        """Note a test that skipped."""
        self._note(report)

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        """Note a whole file that skipped while it was read."""
        self._note(report)

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node: Any, error: object) -> None:
        """Take over what a pytest-xdist worker found while it read the files."""
        self.found.update(getattr(node, "workeroutput", {}).get(_OUTPUT_KEY, {}))

    def pytest_sessionfinish(self, session: pytest.Session) -> None:
        """Turn a passing run into a failing one when a skip was not expected."""
        worker_output = getattr(session.config, "workeroutput", None)
        if worker_output is not None:
            worker_output[_OUTPUT_KEY] = self.found
        elif self.found and session.exitstatus == pytest.ExitCode.OK:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED

    def pytest_terminal_summary(self, terminalreporter: Any) -> None:
        """Name the tests, and say what to do about them."""
        if not self.found:
            return
        terminalreporter.section("unexpected skipped tests", red=True, bold=True)
        for name, reason in sorted(self.found.items()):
            terminalreporter.write_line(f"{name}: {reason}")
        terminalreporter.write_line(
            "In CI these must run. Give the machine what they need, or list the reason "
            "in tests/services/ci_skip_gate.py."
        )


def pytest_configure(config: pytest.Config) -> None:
    """Switch the gate on in CI only."""
    if os.getenv("CI", "").strip().lower() == "true":
        config.pluginmanager.register(SkipGate(), "ci-skip-gate")

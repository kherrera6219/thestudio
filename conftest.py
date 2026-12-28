from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

# Prevent background OpenTelemetry BatchSpanProcessor threads from attempting
# network exports to http://jaeger:4318 during unit tests and logging closed-stream
# errors on interpreter shutdown.
os.environ.setdefault("OTEL_SDK_DISABLED", "true")

# Ensure the repo root is on sys.path so that:
#   - shared_runtime.*  is importable as a top-level package
#   - from services.orchestrator.orchestrator.xxx import ...  works via namespace packages
_REPO_ROOT = Path(__file__).resolve().parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

# Service package roots. Most test modules insert the one they need themselves,
# but a module that forgets is only importable by accident of collection order —
# and under the default "prepend" import mode a miss also let a test *directory*
# named after a real package (tests/services/orchestrator, tests/shared_runtime) get imported as that package, emptying it
# for every later module. Registering the roots here once removes the ordering
# dependency; `importmode = "importlib"` in pyproject removes the shadowing.
_SERVICE_ROOTS = (
    _REPO_ROOT / "shared_runtime",
    _REPO_ROOT / "services" / "orchestrator",
    _REPO_ROOT / "services" / "api-gateway",
    _REPO_ROOT / "services" / "protocol-bus-mcp",
    _REPO_ROOT / "services" / "render-worker",
)
for _service_root in _SERVICE_ROOTS:
    if _service_root.is_dir() and str(_service_root) not in sys.path:
        sys.path.insert(0, str(_service_root))

# tests/services holds shared test helpers imported by bare name, most notably
# live_stack_auth. Under importlib mode nothing puts that directory on sys.path,
# so those imports resolved only when some *other* module had already inserted
# it -- the exact ordering dependency the block above exists to remove, just
# missed for the helper directory. Without this, `pytest tests/services/` fails
# collection outright with ModuleNotFoundError: live_stack_auth.
_TEST_HELPER_ROOTS = (_REPO_ROOT / "tests" / "services",)
for _helper_root in _TEST_HELPER_ROOTS:
    if _helper_root.is_dir() and str(_helper_root) not in sys.path:
        sys.path.insert(0, str(_helper_root))

# An answer that is not what the API description says is served and logged; here it fails.
from shared_runtime import api_answers  # noqa: E402

api_answers.FAIL_ON_MISFIT = True

# In CI, a test that skips for a reason nobody listed fails the run.
pytest_plugins = ("ci_skip_gate",)

_INITIAL_ROOT_ENTRIES: set[str] = set()


def pytest_sessionstart(session) -> None:
    """Record root entries before test session begins to guard against test leakage."""
    global _INITIAL_ROOT_ENTRIES
    try:
        _INITIAL_ROOT_ENTRIES = {p.name for p in _REPO_ROOT.iterdir()}
    except Exception:
        _INITIAL_ROOT_ENTRIES = set()


def pytest_sessionfinish(session, exitstatus: int) -> None:
    """Assert that no test leaked untracked artifacts directly into repository root."""
    if hasattr(session.config, "workerinput"):
        # Under pytest-xdist each worker finishes on its own; a worker that is done
        # early would delete backups/ while another worker's script test is still
        # writing there. Only the controller cleans up, once every worker is done.
        return
    try:
        current_entries = {p.name for p in _REPO_ROOT.iterdir()}
    except Exception:
        return
    new_entries = current_entries - _INITIAL_ROOT_ENTRIES
    ignored = {
        ".pytest_cache",
        ".coverage",
        "coverage.xml",
        "htmlcov",
        ".mypy_cache",
        ".ruff_cache",
        ".ruff-cache",
        "backups",
        "output",
        "workspaces",
    }
    leaked = new_entries - ignored

    # Clean up transient runtime outputs created by tests if they were not initially present
    for transient_dir in ("backups", "output", "workspaces"):
        p = _REPO_ROOT / transient_dir
        if p.exists() and transient_dir not in _INITIAL_ROOT_ENTRIES:
            try:
                import shutil

                if p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    p.unlink(missing_ok=True)
            except Exception:
                pass

    if leaked:
        raise RuntimeError(
            f"Test root pollution detected: tests created files/directories directly in repository root: {sorted(leaked)}"
        )


@pytest.fixture
def stand_in_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    """For a test whose orchestrator is made up and answers only what the test looks at."""
    monkeypatch.setattr(api_answers, "FAIL_ON_MISFIT", False)


@pytest.fixture(autouse=True)
def _no_leftover_studio_activity() -> None:
    """A finished step counts as work for some seconds; don't let it reach the next test."""
    activity = sys.modules.get("orchestrator.studio.activity")
    if activity is not None:
        activity.reset()


@pytest.fixture(autouse=True)
def _no_pause_between_takes(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed clip is tried again at once here; the tests of the pause set their own."""
    for name in ("orchestrator.studio_takes", "services.orchestrator.orchestrator.studio_takes"):
        if (takes := sys.modules.get(name)) is not None:
            monkeypatch.setattr(takes, "RETRY_PAUSE_S", 0.0)

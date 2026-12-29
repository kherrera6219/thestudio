"""One reference number finds the whole story: request, job, render, crash and carrying on.

The gateway, the orchestrator and the render worker are three real servers that write JSON
logs, as in production. ``live_orchestrator.py`` says what is not real.
"""

from __future__ import annotations

import importlib
import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "services"))

from test_live_job_recovery import Live, database, live  # noqa: F401
from test_studio_productions import pg_dsn  # noqa: F401

from shared_runtime import logging_config, recent_errors, reference
from shared_runtime.audit_identity import clean_request_id, new_request_id

BROKEN_OFF, FINISHED = "k7f3-92qd-4m8x", "p2vw-6hsa-9c3t"


class Server:
    """One more of the studio's services, with its log in a file."""

    def __init__(self, folder: Path, name: str, app: str, path: str, env: dict[str, str]) -> None:
        import socket

        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        self.path = folder / f"{name}.log"
        kept = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "LANG", "TMPDIR"}}
        python_path = os.pathsep.join((str(ROOT), str(ROOT / "services" / path)))
        with self.path.open("ab") as log:
            self.process = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", app, "--port", str(port)],
                env={**kept, "PYTHONPATH": python_path, "LOG_FORMAT": "json", **env},
                cwd=folder,
                stdout=log,
                stderr=log,
            )

    def answers(self, path: str) -> bool:
        assert self.process.poll() is None, self.path.read_text()[-3000:]
        try:
            return httpx.get(f"{self.url}{path}", timeout=10).status_code < 500
        except httpx.HTTPError:
            return False


def _lines(path: Path, number: str) -> list[dict[str, Any]]:
    """The log lines that a search for the number finds."""
    found = [json.loads(line) for line in path.read_text().splitlines() if number in line]
    assert all(line["request_id"] == number for line in found)
    return found


@pytest.fixture
def studio(live, tmp_path):
    worker = Server(
        *(tmp_path, "worker", "render_worker.main:app", "render-worker"),
        {
            "RENDER_WORKER_API_KEY": "worker-key",
            "RENDER_SAMPLE_CLIPS": "1",
            "RENDER_THREADS": "4",
            "RENDER_JOBS_DIR": str(tmp_path / "jobs"),
        },
    )
    gateway = Server(
        *(tmp_path, "gateway", "api_gateway.main:app", "api-gateway"),
        {
            "ORCHESTRATOR_URL": f"http://127.0.0.1:{live.port}",
            "REDIS_URL": "redis://127.0.0.1:1/0",
            "ORCHESTRATOR_ADMIN_API_KEY": "live-key",
            "INTERNAL_SERVICE_API_KEY": "service-key",
            "OTEL_TRACING_ENABLED": "false",
        },
    )
    live.settings = {
        "LIVE_RENDER_URL": worker.url,
        "INTERNAL_SERVICE_API_KEY": "service-key",
        "LOG_FORMAT": "json",
    }
    live.start(**live.settings, LIVE_SLOW_JOB_S="3")
    live.until(lambda: worker.answers("/readyz"), "the worker did not start")
    live.until(lambda: gateway.answers("/health"), "the gateway did not start")
    live.gateway, live.worker = gateway, worker
    yield live
    for server in (gateway, worker):
        server.process.kill()
        server.process.wait(10)


# A whole film with a real FFmpeg, its watched draft included: 40 s alone, longer on a busy machine.
@pytest.mark.timeout(300)
def test_one_number_finds_the_whole_story(studio, tmp_path) -> None:
    studio.write()

    def produce(number: str) -> None:
        answer = httpx.post(
            f"{studio.gateway.url}/v1/productions/{studio.pid}/produce",
            json={},
            headers={"x-api-key": "live-key", "x-request-id": number},
            timeout=30,
        )
        assert answer.status_code == 202, answer.text
        assert answer.headers["x-correlation-id"] == number

    # The page is gone, the studio is killed: who closes the job still says whose it was.
    produce(BROKEN_OFF)
    studio.until(lambda: _lines(studio.worker.path, BROKEN_OFF), "no clip was asked for")
    studio.kill()
    studio.start(**studio.settings)
    studio.until(lambda: studio.count("studio_jobs", "status = 'interrupted'") == 1, "not swept")
    studio.until(
        lambda: any(
            "was interrupted" in line["message"]
            for line in _lines(tmp_path / "orchestrator.log", BROKEN_OFF)
        ),
        "the end of the broken job has another number",
    )

    produce(FINISHED)
    done = "kind = 'pipeline' AND status = 'finished'"
    studio.until(lambda: studio.count("studio_jobs", done) == 1, "the film did not finish", 200)
    assert studio.rows(f"SELECT request_id FROM studio_jobs WHERE {done}") == [(FINISHED,)]

    (asked,) = [
        line for line in _lines(studio.gateway.path, FINISHED) if line.get("event") == "request"
    ]
    assert (asked["service"], asked["status"]) == ("api-gateway", 202)
    job = _lines(tmp_path / "orchestrator.log", FINISHED)
    assert {line["service"] for line in job} == {"orchestrator"}
    assert {"job_started", "job_ended"} <= {line.get("event") for line in job}
    rendered = _lines(studio.worker.path, FINISHED)
    assert {line["service"] for line in rendered} == {"render-worker"}
    assert "render_finished" in {line.get("event") for line in rendered}
    # The first story is not mixed up with the second one.
    broken_off = {line.get("event") for line in _lines(studio.worker.path, BROKEN_OFF)}
    assert "render_finished" not in broken_off
    # What the decision log says about it can be found the same way.
    (entry,) = studio.rows(
        "SELECT detail->>'request_id' FROM studio_audit WHERE action = 'work_started' "
        "ORDER BY seq DESC LIMIT 1"
    )
    assert entry == (FINISHED,)


# ---------------------------------------------------------------------------
# The lines themselves
# ---------------------------------------------------------------------------


@pytest.fixture
def printed(monkeypatch, capsys):
    """What a service prints; ``printed("json")`` starts it."""
    names = ("", logging_config.AUDIT_LOGGER_NAME, "uvicorn", "uvicorn.error", "uvicorn.access")
    logs = [logging.getLogger(name) for name in names]
    kept = [(log, log.handlers[:], log.level, log.propagate) for log in logs]

    def start(log_format: str) -> Any:
        for log in logs[1:]:
            log.setLevel(logging.NOTSET)  # another test's server may have silenced its own lines
        monkeypatch.setenv("LOG_FORMAT", log_format)
        for log in logs[2:]:  # a server that ran in this process may have made it quiet
            log.setLevel(logging.NOTSET)
        logging_config.configure_logging("a-service")
        capsys.readouterr()
        return lambda: capsys.readouterr().out.splitlines()

    yield start
    for log, handlers, level, propagate in kept:
        log.handlers[:], log.propagate = handlers, propagate
        log.setLevel(level)


def test_every_kind_of_line_has_it(printed) -> None:
    said = printed("json")
    hexadecimal = "0123456789abcdef" * 2  # looks like a key, and a key is taken out of a line
    for number in (new_request_id(), hexadecimal):
        with reference.using(number):
            logging.getLogger("anything").warning("a warning")
            logging.getLogger("uvicorn.error").error("a crash")
            logging_config.audit_log("something", entry=1)
        assert [json.loads(line)["request_id"] for line in said()] == [number] * 3
    logging.getLogger("anything").warning("outside")
    assert json.loads(said()[0])["request_id"] == ""

    said = printed("plain")
    with reference.using("r-1"):
        try:
            raise ValueError("no")
        except ValueError:
            logging.getLogger("anything").exception("it broke")
        logging_config.audit_log("something", entry=1)
    first, *trace, audit = said()
    assert first.endswith("anything: it broke [ref r-1]") and trace[-1] == "ValueError: no"
    assert audit.endswith("something entry=1 request_id=r-1")


def test_a_number_made_here_can_be_read_out() -> None:
    made = {new_request_id() for _ in range(200)}
    assert len(made) == 200
    for number in made:
        assert clean_request_id(number) == number and len(number) == 14
        assert logging_config._redact_text(f"see {number}.") == f"see {number}."


@pytest.mark.parametrize(
    ("module", "path"),
    [
        ("protocol_bus.mcp_server", "protocol-bus-mcp"),
        ("dashboard.main", "dashboard"),
        ("render_worker.main", "render-worker"),
        ("orchestrator.main", "orchestrator"),
        ("api_gateway.main", "api-gateway"),
    ],
)
def test_every_service_takes_it_from_the_caller(module, path, monkeypatch) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "services" / path))
    app = importlib.import_module(module).app
    outermost = app.user_middleware[0].cls
    assert outermost is reference.ReferenceMiddleware


def test_errors_are_counted_without_their_words(monkeypatch) -> None:
    recent_errors.clear()
    try:
        record = logging.LogRecord("x", logging.ERROR, "", 0, "the secret script", (), None)
        record.request_id = "r-1"
        recent_errors.HANDLER.handle(record)
        recent_errors.HANDLER.handle(record)
        recent_errors.note("r-2", at=record.created - 2 * recent_errors.HOUR_S)
        recent_errors.note("r-3", at=record.created - 2 * recent_errors.DAY_S)
        now = record.created
        found = recent_errors.summary(recent_errors.entries(now), now)
        assert (found["hour"], found["day"]) == (1, 2)
        assert set(found["references"]) == {"r-1", "r-2"}
        assert "secret" not in repr(recent_errors._seen)
    finally:
        recent_errors.clear()

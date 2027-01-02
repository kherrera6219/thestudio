"""A real orchestrator is killed, stopped and started again in the middle of a film.

The process, its server, PostgreSQL, the render worker's code and FFmpeg are real; see
``live_orchestrator.py`` for what is not. Leases and sweeps are short here, so what takes
75 seconds in the studio takes about four.
"""

from __future__ import annotations

import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "services"))

from test_studio_productions import pg_dsn  # noqa: F401

psycopg = pytest.importorskip("psycopg")

IDEA = "A small robot finds a lost kite and brings it home. 30 seconds, please."
KEY = {"x-api-key": "live-key"}


@pytest.fixture
def database(pg_dsn):
    """A new database that the orchestrator migrates itself."""
    name = f"studio_live_{os.getpid()}"
    with psycopg.connect(pg_dsn, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {name}")
    yield f"{pg_dsn.rsplit(' dbname=', 1)[0]} dbname={name}"
    with psycopg.connect(pg_dsn, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


class Live:
    """One orchestrator process at a time on one database, and the film it works on."""

    def __init__(self, dsn: str, folder: Path) -> None:
        self.dsn = dsn
        self.folder = folder
        self.process: subprocess.Popen[bytes] | None = None
        self.pid = ""
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            self.port = free.getsockname()[1]
        self.api = httpx.Client(base_url=f"http://127.0.0.1:{self.port}", headers=KEY, timeout=30)

    def start(self, **extra: str) -> None:
        kept = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "LANG", "TMPDIR"}}
        env = {
            **kept,
            "PYTHONPATH": os.pathsep.join(
                str(ROOT / part)
                for part in (
                    "",
                    "services/orchestrator",
                    "services/render-worker",
                    "tests/services",
                )
            ),
            "OTEL_SDK_DISABLED": "true",
            "OTEL_TRACING_ENABLED": "false",
            "POSTGRES_URL": f"{self.dsn} application_name=live_{self.port}",
            "MIGRATION_POSTGRES_URL": self.dsn,
            "REDIS_URL": "redis://127.0.0.1:1/0",
            "PROTOCOL_BUS_CONSUMER_ENABLED": "false",
            "ORCHESTRATOR_ADMIN_API_KEY": "live-key",
            "STUDIO_MEDIA_PROVIDER": "sample",
            "STUDIO_BACKUP_DIR": str(self.folder / "backups"),
            "RENDER_SAMPLE_CLIPS": "1",
            "RENDER_WORKER_API_KEY": "worker-key",
            "LIVE_MEDIA_DIR": str(self.folder),
            "STUDIO_JOB_LEASE_SECONDS": "3",
            "STUDIO_JOB_HEARTBEAT_SECONDS": "0.5",
            "STUDIO_JOB_SWEEP_SECONDS": "0.5",
            **extra,
        }
        with (self.folder / "orchestrator.log").open("ab") as log:
            self.process = subprocess.Popen(
                [
                    *(sys.executable, "-m", "uvicorn", "live_orchestrator:app"),
                    *("--port", str(self.port), "--timeout-graceful-shutdown", "3"),
                ],
                env=env,
                cwd=self.folder,
                stdout=log,
                stderr=log,
            )
        self.until(self._answers, "the orchestrator did not start")

    def _answers(self) -> bool:
        assert self.process and self.process.poll() is None, self.log()
        try:
            return bool(self.api.get("/livez").json()["db_ready"])
        except httpx.HTTPError:
            return False

    def log(self) -> str:
        return (self.folder / "orchestrator.log").read_text()[-3000:]

    def until(self, true, problem: str, seconds: float = 30) -> float:
        started = time.monotonic()
        while not true():
            assert time.monotonic() - started < seconds, f"{problem}\n{self.log()}"
            time.sleep(0.02)
        return time.monotonic() - started

    def kill(self) -> None:
        if self.process is not None:
            self.process.send_signal(signal.SIGKILL)
            self.process.wait(10)
            # The database still finishes what was sent to it. Until those sessions are gone, a
            # count can miss the last thing that was saved.
            self.until(lambda: not self.sessions(), "the killed studio is still connected")

    def sessions(self) -> int:
        return self.count("pg_stat_activity", f"application_name = 'live_{self.port}'")

    def ask(self, method: str, step: str = "", code: int = 200, **body: Any) -> Any:
        path = f"/internal/productions/{self.pid}{'/' if step else ''}{step}"
        answer = self.api.request(method, path, json=body or None)
        assert answer.status_code == code, f"{step}: {answer.text[:500]}\n{self.log()}"
        return answer.json()

    def write(self) -> None:
        made = self.api.post("/internal/productions", json={"title": "The Kite"})
        assert made.status_code == 201, made.text
        self.pid = made.json()["production_id"]
        self.ask("POST", "producer", message=IDEA)
        self.ask("POST", "rights-review", vault={})
        self.ask("POST", "lock-brief", cost_cap_usd=50)
        assert self.ask("POST", "script", vault={})["status"] == "ready"

    def carry_on(self) -> None:
        self.ask("POST", "produce", 202, wait=False)

    def rows(self, sql: str) -> list[Any]:
        with psycopg.connect(self.dsn) as conn:
            return conn.execute(sql).fetchall()

    def count(self, table: str, where: str) -> int:
        return int(self.rows(f"SELECT COUNT(*) FROM {table} WHERE {where}")[0][0])

    def check_tidy(self) -> None:
        """Nothing is left half open after an interruption."""
        assert self.count("studio_jobs", "status = 'running'") == 0
        assert self.count("studio_spend_reservations", "status = 'reserved'") == 0
        assert self.count("production_takes", "status = 'running'") == 0
        assert self.count("production_shots", "status = 'generating'") == 0


@pytest.fixture
def live(database, tmp_path):
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("FFmpeg is missing")
    studio = Live(database, tmp_path)
    yield studio
    studio.kill()


# Three kills and a whole film: about 30 s alone, and longer beside other tests.
@pytest.mark.timeout(480)
def test_a_killed_studio_carries_on_where_it_was(live) -> None:
    live.start(LIVE_SLOW_JOB_S="0.6")
    live.write()
    stages = {
        "while clips are out": lambda: live.count(
            "studio_spend_reservations",
            "status = 'reserved' AND purpose = 'clip' AND submitted_at IS NOT NULL",
        ),
        "after a clip was stored": lambda: live.count(
            "production_assets", "role = 'clip' AND kind = 'video'"
        ),
        "while the cut is rendered": lambda: live.count(
            "studio_jobs", "status = 'running' AND step = 'cutting the film together'"
        ),
    }
    lost = 0.0
    for stage, reached in stages.items():
        live.carry_on()
        live.until(reached, f"never {stage}", 90)
        live.kill()
        open_clips = live.count(
            "studio_spend_reservations",
            "status = 'reserved' AND submitted_at IS NOT NULL AND amount_usd > 0",
        )
        lost += open_clips
        kept = live.count("production_assets", "role = 'clip'")
        live.start(LIVE_SLOW_JOB_S="0.3")
        # In the studio: a 60 s lease and a sweep every 15 s, so at most 75 s.
        live.until(lambda: live.ask("GET")["interrupted_run"], f"{stage}: not noticed", 10)
        seen = live.ask("GET")
        assert seen["running_job"] is None and live.ask("GET", "produce")["running"] is False
        assert seen["interrupted_run"]["reason"] == "theStudio stopped unexpectedly"
        assert "interrupted" in seen["interrupted_run"]["message"]
        live.check_tidy()
        assert live.count("production_assets", "role = 'clip'") == kept
        assert live.count("production_shots", "status IN ('generated', 'approved')") == kept
        # A clip that was out and never came back counts at its price; it was sent.
        assert lost >= 1 and seen["cost_actual_usd"] == kept + lost, stage
    assert seen["interrupted_run"]["step"] == "cutting the film together"

    live.carry_on()
    assert live.ask("GET")["running_job"]["kind"] == "pipeline"
    # The 30-second film renders slowly on a small machine.
    live.until(lambda: not live.ask("GET", "produce")["running"], "never finished", 150)
    done = live.ask("GET")
    assert done["status"] == "in_review" and done["interrupted_run"] is None
    live.check_tidy()
    # Each shot was kept once: nothing that was stored was filmed again.
    assert live.rows(
        "SELECT COUNT(*), COUNT(DISTINCT shot_id) FROM production_assets WHERE role = 'clip'"
    ) == [(3, 3)]
    assert live.count("production_assets", "kind = 'master'") == 1
    assert done["cost_actual_usd"] == 3 + lost


@pytest.mark.timeout(180)
def test_a_stopped_studio_ends_its_work_properly(live) -> None:
    live.start(LIVE_SLOW_JOB_S="60", STUDIO_SHUTDOWN_GRACE_SECONDS="1.5")
    live.write()
    live.ask("POST", "shoot", 202, film_without=[], wait=False)
    live.until(lambda: live.count("studio_spend_reservations", "status = 'reserved'"), "no job")
    second = live.api.post("/internal/productions", json={"title": "Another"}).json()
    assert live.process is not None
    live.process.send_signal(signal.SIGTERM)
    stopping = time.monotonic()

    def refused() -> bool:
        answer = live.api.post(
            f"/internal/productions/{second['production_id']}/generate",
            json={"kind": "image", "prompt": "a kite"},
        )
        return answer.status_code == 503 and "shutting down" in answer.text

    # It still answers, and says that the shoot goes on, but it takes nothing new.
    live.api.patch(f"/internal/productions/{second['production_id']}", json={"title": "B"})
    with psycopg.connect(live.dsn) as conn:
        conn.execute("UPDATE productions SET status = 'brief_locked' WHERE title = 'B'")
    live.until(refused, "new work was not refused", 1)
    assert live.ask("GET", "shoot")["running"] is True
    assert live.process.wait(15) in {0, -signal.SIGTERM}
    assert 1.5 <= time.monotonic() - stopping < 10
    # Written by the process that stopped: no lease had to run out.
    assert live.rows("SELECT status, error FROM studio_jobs WHERE kind = 'shoot'") == [
        ("interrupted", "theStudio was shut down")
    ]
    live.check_tidy()

    live.start()
    seen = live.ask("GET")
    assert seen["interrupted_run"]["reason"] == "theStudio was shut down"
    assert live.ask("POST", "shoot", 202, wait=True)["shots_generated"] == 3


@pytest.mark.timeout(180)
def test_stop_pressed_in_another_process(live, tmp_path) -> None:
    """The console may be talking to another orchestrator than the one that films."""
    live.start(
        LIVE_SLOW_JOB_S="2.5", STUDIO_JOB_HEARTBEAT_SECONDS="60", STUDIO_JOB_LEASE_SECONDS="90"
    )
    live.write()
    folder = tmp_path / "other"
    folder.mkdir()
    other = Live(live.dsn, folder)
    other.start()
    try:
        other.pid = live.pid
        sent = "status = 'reserved' AND purpose = 'clip' AND submitted_at IS NOT NULL"
        cost = 0
        for now in (True, False):  # at once, and then after what is out
            live.carry_on()
            live.until(lambda: live.count("studio_spend_reservations", sent), "no clip was sent")
            pressed = time.monotonic()
            other.ask("POST", "stop", now=now)
            # It answers without waiting for the job of 2.5 s. A busy machine needed 1.1 s.
            assert time.monotonic() - pressed < 2
            made = live.count("studio_spend_reservations", "TRUE")
            live.until(lambda: other.ask("GET")["stopped_run"], "it did not stop", 10)
            took = time.monotonic() - pressed
            assert live.count("studio_spend_reservations", "TRUE") == made
            live.check_tidy()
            seen = other.ask("GET")
            assert seen["stopped_run"]["now"] is now and seen["status"] == "in_production"
            kept = live.count("production_assets", "role = 'clip'")
            if now:  # sent, given up and counted
                assert kept == 0 and seen["cost_actual_usd"] >= 1 and took < 4
            else:  # it came back and is kept
                assert kept >= 1 and seen["cost_actual_usd"] == cost + kept
            cost = seen["cost_actual_usd"]
    finally:
        other.kill()


@pytest.mark.timeout(180)
def test_work_that_ends_in_the_grace_time_is_not_interrupted(live) -> None:
    live.start(LIVE_SLOW_JOB_S="0.3", STUDIO_SHUTDOWN_GRACE_SECONDS="40")
    live.write()
    live.ask("POST", "shoot", 202, wait=False)
    assert live.process is not None
    live.process.send_signal(signal.SIGTERM)
    assert live.process.wait(45) in {0, -signal.SIGTERM}
    assert live.rows("SELECT status FROM studio_jobs WHERE kind = 'shoot'") == [("finished",)]
    assert live.count("production_shots", "status = 'generated'") == 3

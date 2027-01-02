"""The studio as real processes with a full library, for ``speed_test.py``.

Gateway, orchestrator, render worker and Redis each run on their own, as in Docker, on a new
database that is dropped at the end. Two things are not real: media files are in a folder
instead of object storage, and the AI providers are the free sample ones
(``tests/services/live_orchestrator.py``). So it costs nothing and needs no key.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import psycopg

ROOT = Path(__file__).resolve().parents[1]
KEY = "speed-test-key"
IDEA = "A small robot finds a lost kite and brings it home. 30 seconds, please."
_PATH = ("", *(f"services/{one}" for one in ("orchestrator", "api-gateway", "render-worker")))


def _free_port() -> int:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        return int(free.getsockname()[1])


class Stack:
    def __init__(self, admin_dsn: str, folder: Path, root: Path = ROOT) -> None:
        self.admin_dsn = admin_dsn
        self.folder = folder
        self.root = root
        self.name = f"studio_speed_{os.getpid()}"
        self.dsn = f"{admin_dsn.rsplit('dbname=', 1)[0]}dbname={self.name}"
        self.ports = {
            name: _free_port() for name in ("redis", "worker", "orchestrator", "gateway", "counted")
        }
        self.processes: dict[str, subprocess.Popen[bytes]] = {}
        self.gateway = f"http://127.0.0.1:{self.ports['gateway']}"
        self.counted = f"http://127.0.0.1:{self.ports['counted']}"
        self.api = httpx.Client(base_url=self.gateway, headers={"x-api-key": KEY}, timeout=60)

    # --- processes ------------------------------------------------------------

    def _env(self, dsn: str) -> dict[str, str]:
        kept = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "LANG", "TMPDIR"}}
        paths = [*(str(self.root / part) for part in _PATH), str(self.root / "tests" / "services")]
        return {
            **kept,
            "PYTHONPATH": os.pathsep.join(paths),
            "OTEL_SDK_DISABLED": "true",
            "OTEL_TRACING_ENABLED": "false",
            "LOG_LEVEL": "WARNING",
            "POSTGRES_URL": dsn,
            "MIGRATION_POSTGRES_URL": dsn,
            "REDIS_URL": f"redis://127.0.0.1:{self.ports['redis']}/0",
            "PROTOCOL_BUS_CONSUMER_ENABLED": "false",
            "INTERNAL_SERVICE_API_KEY": "speed-test-internal",
            "ORCHESTRATOR_ADMIN_API_KEY": KEY,
            "ORCHESTRATOR_URL": f"http://127.0.0.1:{self.ports['orchestrator']}",
            # All users share one key here, so the limit for one caller would stop the test.
            "API_RATE_LIMIT_PER_MINUTE": "1000000",
            "API_READ_RATE_LIMIT_PER_MINUTE": "1000000",
            "STUDIO_MEDIA_PROVIDER": "sample",
            "STUDIO_BACKUP_DIR": str(self.folder / "backups"),
            "STUDIO_UPKEEP": "off",
            "RENDER_SAMPLE_CLIPS": "1",
            "RENDER_WORKER_API_KEY": "worker-key",  # the one in live_orchestrator.py
            "LIVE_MEDIA_DIR": str(self.folder),
            "LIVE_RENDER_URL": f"http://127.0.0.1:{self.ports['worker']}",
        }

    def _start(self, name: str, *command: str, dsn: str = "") -> None:
        with (self.folder / f"{name}.log").open("ab") as log:
            self.processes[name] = subprocess.Popen(
                command, env=self._env(dsn or self.dsn), cwd=self.folder, stdout=log, stderr=log
            )

    def _serve(self, name: str, app: str, dsn: str = "") -> None:
        port = str(self.ports[name])
        self._start(name, sys.executable, "-m", "uvicorn", app, "--port", port, dsn=dsn)

    def start_redis(self) -> None:
        port = str(self.ports["redis"])
        self._start("redis", "redis-server", "--port", port, "--save", "", "--appendonly", "no")

    def start_worker(self) -> None:
        self._serve("worker", "render_worker.main:app")

    def start(self) -> None:
        for tool in ("redis-server", "ffmpeg", "ffprobe"):
            if not shutil.which(tool):
                raise SystemExit(f"{tool} is missing; install it to run the speed test")
        with psycopg.connect(self.admin_dsn, autocommit=True) as admin:
            admin.execute(f"CREATE DATABASE {self.name}")  # nosec B608 - our own name
        self.start_redis()
        self.start_worker()
        self._serve("orchestrator", "live_orchestrator:app")
        self._serve("gateway", "api_gateway.main:app")
        self.until_ready()

    def start_counted(self, dsn: str) -> None:
        """A second orchestrator on the same database, whose statements are counted."""
        self._serve("counted", "live_orchestrator:app", dsn=dsn)
        # Its /readyz also asks for the object storage that is not there.
        self._until(lambda: self.api.get(f"{self.counted}/livez").json()["db_ready"])

    def until_ready(self) -> None:
        self._until(lambda: self.api.get("/readyz").status_code == 200)

    def _until(self, true: Callable[[], bool], seconds: float = 60) -> None:
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            for name, process in self.processes.items():
                if process.poll() is not None:
                    raise SystemExit(f"{name} stopped:\n{self.log(name)}")
            try:
                if true():
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        logs = "\n".join(self.log(name) for name in self.processes)
        raise SystemExit(f"the studio did not start\n{logs}")

    def log(self, name: str) -> str:
        return (self.folder / f"{name}.log").read_text(errors="replace")[-2000:]

    def kill(self, name: str) -> None:
        process = self.processes.pop(name, None)
        if process is not None:
            process.send_signal(signal.SIGKILL)
            process.wait(10)

    def close(self) -> None:
        for name in list(self.processes):
            self.kill(name)
        with psycopg.connect(self.admin_dsn, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {self.name} WITH (FORCE)")  # nosec B608

    # --- films ----------------------------------------------------------------

    def _ask(self, method: str, path: str, **body: Any) -> dict[str, Any]:
        answer = self.api.request(method, path, json=None if method == "GET" else body)
        if answer.status_code >= 400:
            raise SystemExit(f"{method} {path} answered {answer.status_code}: {answer.text[:300]}")
        return dict(answer.json())

    def begin_film(self) -> str:
        """Write a film and start its shoot. It goes on by itself."""
        pid = str(self._ask("POST", "/v1/productions", title="The Kite")["production_id"])
        film = f"/v1/productions/{pid}"
        self._ask("POST", f"{film}/producer", message=IDEA)
        self._ask("POST", f"{film}/rights-review")
        self._ask("POST", f"{film}/lock-brief", cost_cap_usd=500)
        self._ask("POST", f"{film}/script")
        self._ask("POST", f"{film}/produce", wait=False)
        return pid

    def is_filming(self, pid: str) -> bool:
        return self._ask("GET", f"/v1/productions/{pid}")["running_job"] is not None

    @contextlib.contextmanager
    def shooting(self) -> Iterator[None]:
        """Films are made one after another until the block ends; sample films are short."""
        over = threading.Event()

        def films() -> None:
            while not over.is_set():
                self.finish_film(self.begin_film())

        with ThreadPoolExecutor(1) as crew:
            work = crew.submit(films)
            try:
                yield
            finally:
                over.set()
                work.result()  # says so if a film failed

    def finish_film(self, pid: str, seconds: float = 300) -> None:
        until = time.monotonic() + seconds
        while self.is_filming(pid):
            if time.monotonic() > until:
                raise SystemExit(f"the sample film did not finish\n{self.log('orchestrator')}")
            time.sleep(0.5)
        status = self._ask("GET", f"/v1/productions/{pid}")["status"]
        if status != "in_review":
            raise SystemExit(f"the sample film is {status}\n{self.log('orchestrator')}")

    def fill(self, template: str, productions: int) -> dict[str, int]:
        """Copy the finished film until the studio has ``productions`` of them."""
        with psycopg.connect(self.dsn) as conn:
            for statement in _FILL:
                conn.execute(statement, {"like": template, "many": productions})
        with psycopg.connect(self.dsn, autocommit=True) as conn:
            conn.execute("VACUUM ANALYZE")
            return {
                table: int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])  # type: ignore[index]  # nosec B608
                for table in ("productions", "production_shots", "production_assets", "studio_jobs")
            }


# The sample film is short and its texts are too. A film written by a model has about 45 KB of
# script, conversation and reports, 12 shots (one in ten has 60, one in a hundred 400) and four
# files for each shot. The texts are random, so that they do not compress away.
_NOISE = "(SELECT string_agg(md5({key} || g || random()), ' ') FROM generate_series(1, {n}) g)"
_FILMS = """CREATE TEMP TABLE films AS
    SELECT 'prod-speed-' || lpad(n::text, 6, '0') AS pid, n,
           CASE WHEN n %% 100 = 7 THEN 400 WHEN n %% 10 = 3 THEN 60 ELSE 12 END AS shots,
           NOW() - n * INTERVAL '6 hours' AS at
    FROM generate_series(1, %(many)s) n"""
_FILL = (
    _FILMS,
    f"""INSERT INTO productions (production_id, title, tier, status, target_runtime_s, brief_json,
            brief_locked_at, cost_estimate_usd, cost_cap_usd, cost_actual_usd, metadata_json,
            created_by, created_at, updated_at, deleted_at)
        SELECT f.pid, 'Film ' || f.n || ' ' || (ARRAY['kite', 'harbor', 'winter'])[1 + f.n %% 3],
               p.tier,
               (ARRAY['delivered', 'delivered', 'delivered', 'delivered', 'delivered', 'delivered',
                      'in_review', 'draft', 'brief_locked', 'cancelled'])[1 + (f.n / 3) %% 10],
               p.target_runtime_s,
               p.brief_json || jsonb_build_object('notes', {_NOISE.format(key="f.pid", n=60)}),
               p.brief_locked_at, p.cost_estimate_usd, p.cost_cap_usd, p.cost_actual_usd,
               p.metadata_json || jsonb_build_object(
                   'script', COALESCE(p.metadata_json->'script', '{{}}')
                       || jsonb_build_object('draft_notes', {_NOISE.format(key="f.pid", n=800)}),
                   'producer_history', {_NOISE.format(key="f.pid", n=500)}),
               p.created_by, f.at, f.at,
               CASE WHEN f.n %% 40 = 0 THEN f.at END
        FROM films f JOIN productions p ON p.production_id = %(like)s""",  # nosec B608
    """INSERT INTO production_scenes (scene_id, production_id, ordinal, title, summary, metadata_json)
        SELECT f.pid || ':sc' || s, f.pid, s, 'Scene ' || s, repeat('What happens here. ', 6), '{}'
        FROM films f, generate_series(1, GREATEST(3, f.shots / 8)) s""",
    """CREATE TEMP TABLE liked AS
        SELECT *, ROW_NUMBER() OVER (ORDER BY shot_id) - 1 AS nr, COUNT(*) OVER () AS cnt
        FROM production_shots WHERE production_id = %(like)s""",
    """INSERT INTO production_shots (shot_id, production_id, scene_id, ordinal, description,
            duration_s, style, location, camera, dialogue, characters_json, status, metadata_json,
            created_at, updated_at)
        SELECT f.pid || ':sh' || i, f.pid, f.pid || ':sc' || 1 + i %% GREATEST(3, f.shots / 8), i,
               l.description, l.duration_s, l.style, l.location, l.camera, l.dialogue,
               l.characters_json, l.status, l.metadata_json, f.at, f.at
        FROM films f, generate_series(1, f.shots) i JOIN liked l ON l.nr = i %% l.cnt""",
    """CREATE TEMP TABLE files AS
        SELECT *, ROW_NUMBER() OVER (PARTITION BY kind ORDER BY asset_id) AS nr
        FROM production_assets WHERE production_id = %(like)s""",
    """INSERT INTO production_assets (asset_id, production_id, shot_id, kind, role, uri, mime_type,
            duration_s, width, height, provider, model, cost_usd, metadata_json, created_at)
        SELECT f.pid || '-' || i || '-' || a.kind || k, f.pid,
               CASE WHEN a.shot_id IS NOT NULL THEN f.pid || ':sh' || i END, a.kind, a.role,
               'speed://' || f.pid || '/' || i || a.kind || k, a.mime_type, a.duration_s, a.width,
               a.height, a.provider, a.model, a.cost_usd, a.metadata_json,
               f.at + i * INTERVAL '1 second'
        FROM films f, generate_series(1, f.shots) i, generate_series(1, 2) k
        JOIN files a ON a.nr = 1 AND a.kind IN ('video', 'image')""",
    """INSERT INTO production_assets SELECT f.pid || '-' || a.asset_id, f.pid, NULL, a.kind, a.role,
            'speed://' || f.pid || a.asset_id, a.content_digest, a.mime_type, a.duration_s, a.width,
            a.height, a.provider, a.model, a.cost_usd, a.metadata_json, f.at
        FROM films f, files a WHERE a.shot_id IS NULL""",
    """INSERT INTO production_takes (take_id, production_id, shot_id, take_number, asset_id,
            provider, model, prompt, status, score, cost_usd, metadata_json, created_at, updated_at)
        SELECT f.pid || '-t' || i || '-' || k, f.pid, f.pid || ':sh' || i, k,
               f.pid || '-' || i || '-video' || k, 'sample', 'sample', repeat('A paper boat. ', 60),
               'succeeded', 0.9, 0.4, '{}', f.at, f.at
        FROM films f, generate_series(1, f.shots) i, generate_series(1, 2) k""",
    """INSERT INTO studio_spend_reservations (reservation_id, production_id, purpose, amount_usd,
            actual_usd, status, period, created_at, settled_at)
        SELECT f.pid || '-r' || i, f.pid, 'clip', 0.4, 0.4, 'settled', to_char(f.at, 'YYYY-MM'),
               f.at, f.at
        FROM films f, generate_series(1, f.shots * 4) i""",
    """INSERT INTO studio_jobs (job_id, production_id, kind, status, owner, step, started_at,
            finished_at, lease_until)
        SELECT f.pid || '-j' || i, f.pid, 'pipeline', 'finished', 'speed', '', f.at, f.at, f.at
        FROM films f, generate_series(1, 6) i""",
)

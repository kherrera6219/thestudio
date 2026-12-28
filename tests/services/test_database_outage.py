"""A real PostgreSQL that stops and comes back: what the studio says, and how soon it works."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

if sys.platform == "win32":  # the services run in Linux containers
    pytest.skip("this test starts a PostgreSQL server the Unix way", allow_module_level=True)

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

from orchestrator import main, runtime, storage_core
from orchestrator.auth import AuthContext
from orchestrator.routes import _deps
from test_studio_productions import _find_pg_bin, _free_port

pytest.importorskip("psycopg")


class _Server:
    """One PostgreSQL cluster of this test's own. The server refuses to run as root."""

    def __init__(self, bin_dir: Path, folder: Path, user: str | None) -> None:
        self._bin, self._user, self._folder = bin_dir, user, folder
        self.port = _free_port()
        self.dsn = f"host={folder} port={self.port} user=postgres dbname=postgres"
        self._run("initdb", "-U", "postgres", "-A", "trust", "--no-sync")

    def _run(self, program: str, *args: str) -> None:
        subprocess.run(
            [str(self._bin / program), "-D", str(self._folder / "data"), *args],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            user=self._user,
            cwd=self._folder,
        )

    def start(self) -> None:
        options = f"-p {self.port} -k {self._folder} -c listen_addresses='' -c fsync=off"
        self._run("pg_ctl", "-w", "-l", str(self._folder / "pg.log"), "-o", options, "start")

    def stop(self) -> None:
        self._run("pg_ctl", "-w", "-m", "immediate", "stop")


@pytest.fixture(scope="module")
def server():
    bin_dir = _find_pg_bin()
    if bin_dir is None:
        pytest.skip("no PostgreSQL server programs (initdb) to stop and start")
    user = None
    folder = Path(tempfile.mkdtemp(prefix="studio-outage-"))
    if os.geteuid() == 0:
        try:
            shutil.chown(folder, "postgres")
        except LookupError:
            pytest.skip("PostgreSQL does not run as root, and there is no postgres user")
        user = "postgres"
    cluster = _Server(bin_dir, folder, user)
    cluster.start()
    try:
        yield cluster
    finally:
        with contextlib.suppress(subprocess.CalledProcessError):
            cluster.stop()
        shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture
def studio(server, monkeypatch):
    """The orchestrator's app on that server, without its other background work."""

    async def ping() -> bool:
        return True

    storage_core.close_connection_pool()
    settings = dataclasses.replace(
        main.SETTINGS,
        postgres_url=server.dsn,
        migration_postgres_url_override="",
        object_storage_enabled=False,
        provider_preflight_required=False,
    )
    clean = {
        "settings": settings,
        "redis": SimpleNamespace(ping=ping),
        "redis_ready": False,
        "db_ready": False,
        "db_error": None,
        "db_message": None,
        "startup_lock": None,
        "schema_ready": False,
        "playbooks_offered": False,
        "db_probe": None,
        "self_heal_task": None,
        "studio_busy": {},
        "maintenance_job": None,
    }
    for name, value in clean.items():
        monkeypatch.setitem(main.app.state._state, name, value)
    person = AuthContext(api_key="test", roles={"admin", "internal", "mutate", "read"})
    for guard in (_deps.INTERNAL_AUTH, _deps.MUTATION_AUTH, _deps.READ_AUTH):
        monkeypatch.setitem(main.app.dependency_overrides, guard, lambda: person)
    monkeypatch.setattr(runtime, "SELF_HEAL_INTERVAL_SECONDS", 0.2)
    yield main.app
    storage_core.close_connection_pool()


async def _until(api: httpx.AsyncClient, status: int, limit: float) -> float:
    """The seconds until /readyz answers with ``status``."""
    started = time.monotonic()
    while (answer := await api.get("/readyz")).status_code != status:
        assert time.monotonic() - started < limit, answer.text
        await asyncio.sleep(0.05)
    return time.monotonic() - started


def test_an_outage_shows_at_once_and_ends_by_itself(server, studio) -> None:
    async def run() -> None:
        transport = httpx.ASGITransport(app=studio)
        async with httpx.AsyncClient(transport=transport, base_url="http://studio") as api:
            studio.state.self_heal_task = asyncio.create_task(
                runtime.runtime_self_heal_loop(studio)
            )
            await _until(api, 200, 60)
            made = await api.post("/internal/productions", json={"title": "Paper Boat"})
            assert made.status_code == 201, made.text

            await asyncio.to_thread(server.stop)
            # The first request may find out by itself, before the loop does.
            cut_off = await api.get("/internal/productions")
            assert cut_off.status_code == 503 and cut_off.headers["retry-after"] == "5"
            assert "Try again shortly" in cut_off.json()["detail"]
            await _until(api, 503, 5)
            started = time.monotonic()
            refused = await asyncio.gather(
                *(api.post("/internal/productions", json={"title": "x"}) for _ in range(30))
            )
            assert {r.status_code for r in refused} == {503}
            assert time.monotonic() - started < 2  # known to be away: nobody waits for it
            alive = await api.get("/livez")
            assert alive.status_code == 200 and alive.json()["db_ready"] is False

            await asyncio.to_thread(server.start)
            await _until(api, 200, 10)
            first = await asyncio.gather(*(api.get("/internal/productions") for _ in range(20)))
            assert [r.status_code for r in first] == [200] * 20
            # Nothing that was refused was saved later.
            titles = [p["title"] for p in first[0].json()["productions"]]
            assert titles == ["Paper Boat"]

            studio.state.self_heal_task.cancel()
            await asyncio.gather(studio.state.self_heal_task, return_exceptions=True)

    asyncio.run(run())


def test_a_restart_between_two_checks_goes_unnoticed(server) -> None:
    settings = SimpleNamespace(postgres_url=server.dsn, db_pool_min_size=1, db_pool_max_size=2)
    storage_core.close_connection_pool()
    try:
        storage_core.init_connection_pool(settings)
        with storage_core.get_connection() as conn:
            assert conn.execute("SELECT 1").fetchone() == (1,)
        server.stop()
        server.start()
        # The pooled connection is dead, so it is replaced and not handed out.
        with storage_core.get_connection() as conn:
            assert conn.execute("SELECT 1").fetchone() == (1,)
    finally:
        storage_core.close_connection_pool()


def test_a_connection_that_does_not_answer_in_time_is_closed(server) -> None:
    conn = storage_core.open_connection(server.dsn)
    storage_core.check_answers(conn)
    assert conn.execute("SELECT 2").fetchone() == (2,)  # still in order after a check
    server_side = conn.info.backend_pid
    os.kill(server_side, signal.SIGSTOP)  # it hangs, but its connection stays open
    try:
        with pytest.raises(storage_core.DatabaseFailure, match="did not answer within"):
            storage_core.check_answers(conn, timeout=0.05)
    finally:
        os.kill(server_side, signal.SIGCONT)
    assert conn.closed


def test_which_failures_are_worth_another_try() -> None:
    from psycopg import errors
    from psycopg_pool import PoolTimeout, TooManyRequests

    passing = (PoolTimeout("busy"), TooManyRequests("busy"), errors.AdminShutdown("bye"))
    assert all(
        storage_core.is_passing_failure(exc) for exc in (*passing, errors.DeadlockDetected())
    )
    assert not storage_core.is_passing_failure(errors.DiskFull("full"))
    assert not storage_core.is_passing_failure(errors.QueryCanceled("slow"))


def test_an_answer_says_whether_something_may_be_unsaved() -> None:
    from psycopg import errors

    def ask(method: str, exc: Exception):
        request = SimpleNamespace(method=method, url=SimpleNamespace(path="/x"), scope={})
        return asyncio.run(main._database_failure_handler(request, exc))

    assert b"may not have been saved" in ask("POST", errors.AdminShutdown("bye")).body
    assert b"Try again shortly" in ask("GET", errors.AdminShutdown("host=secret")).body
    with pytest.raises(errors.DiskFull):
        ask("GET", errors.DiskFull("full"))

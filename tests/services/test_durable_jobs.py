"""Who may work on what, for one orchestrator or several on one database (``storage_jobs``)."""

from __future__ import annotations

import asyncio
import importlib
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

from test_studio_backup import SETTINGS, studio  # noqa: F401
from test_studio_productions import client, db, pg_dsn  # noqa: F401
from test_studio_shoot import _locked, _Provider, _registry, storage  # noqa: F401

activity = importlib.import_module("orchestrator.studio.activity")
backup = importlib.import_module("orchestrator.studio_backup")
fence = importlib.import_module("orchestrator.job_fence")
heartbeats = importlib.import_module("orchestrator.heartbeat_service")
job_keeper = importlib.import_module("orchestrator.job_keeper")
jobs = importlib.import_module("orchestrator.storage_jobs")
storage_job_views = importlib.import_module("orchestrator.storage_job_views")
llm = importlib.import_module("orchestrator.llm_delegation")
settling = importlib.import_module("orchestrator.spend_settling")
shoot = importlib.import_module("orchestrator.studio_shoot")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
storage_takes = importlib.import_module("orchestrator.storage_takes")
storage_shots = importlib.import_module("orchestrator.storage_shots")
spend = importlib.import_module("orchestrator.storage_spend")
work_pools = importlib.import_module("orchestrator.work_pools")


def _claim(pid: str | None, kind: str = "shoot", owner: str = "another process") -> Any:
    return jobs.claim(None, pid, kind, owner=owner)


def _expire(job: Any) -> None:
    """The process that held the job has been gone for a while."""
    with jobs.get_connection() as conn:
        conn.execute(
            "UPDATE studio_jobs SET lease_until = NOW() - INTERVAL '1 second' WHERE job_id = %s",
            (job.job_id,),
        )


def _reservations() -> dict[str, tuple[str, float | None]]:
    with jobs.get_connection() as conn:
        rows = conn.execute(
            "SELECT reservation_id, status, actual_usd FROM studio_spend_reservations"
        ).fetchall()
    return {row[0]: (row[1], None if row[2] is None else float(row[2])) for row in rows}


def _status(job: Any) -> tuple[str, str | None]:
    with jobs.get_connection() as conn:
        return conn.execute(
            "SELECT status, error FROM studio_jobs WHERE job_id = %s", (job.job_id,)
        ).fetchone()


@pytest.fixture
def held():
    """Run code as part of a job."""
    tokens = []

    def enter(job: Any) -> Any:
        tokens.append(fence.current_job.set(job))
        return job

    yield enter
    for token in reversed(tokens):
        fence.current_job.reset(token)


# ---------------------------------------------------------------------------
# One job at a time
# ---------------------------------------------------------------------------

STARTER = """
import asyncio, sys
from types import SimpleNamespace
from orchestrator import job_keeper, storage_core, storage_jobs, work_pools

async def main(dsn, pid):
    work_pools.install(asyncio.get_running_loop())
    storage_core.init_connection_pool(
        SimpleNamespace(postgres_url=dsn, db_pool_min_size=5, db_pool_max_size=10))
    keeper = job_keeper.JobKeeper(lambda: None)
    print("ready", flush=True)
    sys.stdin.readline()
    async def start():
        try:
            return (await keeper.claim(pid, "shoot")).job.job_id
        except storage_jobs.JobBusy as exc:
            assert str(exc) == "the studio is already working on this production (shoot)"
    won = [job for job in await asyncio.gather(*(start() for _ in range(50))) if job]
    print(len(won), flush=True)
    storage_core.close_connection_pool()

asyncio.run(main(*sys.argv[1:]))
"""


def test_a_hundred_starts_from_two_processes_make_one_job(db, pg_dsn) -> None:
    pid = _locked(db)
    env = {**os.environ, "PYTHONPATH": f"{ROOT}{os.pathsep}{ROOT / 'services/orchestrator'}"}
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", STARTER, pg_dsn, pid],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            env=env,
        )
        for _ in range(2)
    ]
    try:
        for process in processes:
            assert process.stdout.readline() == "ready\n"
        for process in processes:
            process.stdin.write("go\n")
            process.stdin.flush()
        assert sum(int(process.communicate(timeout=60)[0]) for process in processes) == 1
    finally:
        for process in processes:
            process.kill()
    assert storage_job_views.running_job(None, pid)["kind"] == "shoot"


def test_what_runs_beside_what(db) -> None:
    one, two = _locked(db), _locked(db)
    first = _claim(one)
    with pytest.raises(jobs.JobBusy, match=r"already working on this production \(shoot\)"):
        _claim(one, "render")
    second = _claim(two, "script")
    saving = _claim(None, "backup")  # a backup runs beside productions
    with pytest.raises(jobs.JobBusy, match="a backup is already running"):
        _claim(None, "backup")
    with pytest.raises(jobs.JobBusy, match="a production is still being worked on"):
        _claim(None, "restore")
    for job in (first, second):
        assert jobs.finish(None, job, "finished")
        assert not jobs.finish(None, job, "failed")  # once
    with pytest.raises(jobs.JobBusy, match="a backup is already running"):
        _claim(None, "restore")
    jobs.finish(None, saving, "finished")
    _claim(None, "restore")
    with pytest.raises(jobs.JobBusy, match="a backup is being restored; wait for it"):
        _claim(one)
    with pytest.raises(LookupError):
        with jobs.get_connection() as conn:
            conn.execute("DELETE FROM studio_jobs")
        _claim("nobody")


def test_a_deleted_production_takes_its_jobs_along(db) -> None:
    pid = _locked(db)
    job = _claim(pid)
    with jobs.get_connection() as conn:
        conn.execute("DELETE FROM productions WHERE production_id = %s", (pid,))
    assert not jobs.renew(None, job)  # so its process ends the work


# ---------------------------------------------------------------------------
# The fence
# ---------------------------------------------------------------------------


def test_a_lost_lease_starts_no_paid_work(db, held) -> None:
    pid = _locked(db)
    job = held(_claim(pid))
    rid = spend.reserve(None, pid, 1)["reservation_id"]
    _expire(job)
    with pytest.raises(fence.JobLost):
        spend.reserve(None, pid, 1)
    with pytest.raises(fence.JobLost):
        spend.reserve_text(None, pid, 0.1, purpose="test")
    assert not spend.mark_submitted(None, rid, "gemini")
    assert list(_reservations()) == [rid]

    # Another process closes it and starts its own: the first one stays out.
    other = _claim(pid, "pipeline")
    assert _status(job) == ("interrupted", jobs.GONE)
    assert _reservations()[rid] == ("released", 0)
    with pytest.raises(fence.JobLost):
        asyncio.run(settling.hold(None, lambda: spend.reserve(None, pid, 1)))
    assert not jobs.finish(None, job, "finished") and not jobs.renew(None, job)
    held(other)
    assert spend.mark_submitted(None, spend.reserve(None, pid, 1)["reservation_id"], "gemini")


def test_a_lease_nobody_took_is_renewed_before_spending(db, held) -> None:
    """The PC was asleep, or the database away: the run is alive and goes on."""
    pid = _locked(db)
    job = held(_claim(pid))
    _expire(job)
    made = asyncio.run(settling.hold(None, lambda: spend.reserve(None, pid, 1)))
    assert made["status"] == "reserved" and _status(job)[0] == "running"


def test_a_running_jobs_money_is_not_closed_by_age(db, held) -> None:
    pid = _locked(db)
    job = held(_claim(pid))
    rid = spend.reserve(None, pid, 1)["reservation_id"]
    spend.mark_submitted(None, rid, "gemini")
    take = storage_takes.record_take(None, pid, "s1", status="running")
    assert spend.settle_interrupted(None, production_id=pid, older_than_s=0) == 0
    assert storage_takes.list_takes(None, pid, "s1")[0]["status"] == "running"
    jobs.finish(None, job, "interrupted")
    assert _reservations()[rid] == ("settled", 1)
    assert storage_takes.list_takes(None, pid, "s1")[0]["take_id"] == take["take_id"]
    assert storage_takes.list_takes(None, pid, "s1")[0]["status"] == "failed"


# ---------------------------------------------------------------------------
# After an interruption
# ---------------------------------------------------------------------------


def test_an_interrupted_job_is_put_in_order(db, held) -> None:
    pid = _locked(db)
    old = storage_takes.record_take(None, pid, "s0", status="running")
    asset = {"kind": "video", "role": "clip"}
    earlier = storage_assets.record_asset(None, pid, uri="s3://a/0.mp4", shot_plan_id="s2", **asset)
    storage_takes.record_take(None, pid, "s2", status="succeeded", asset_id=earlier["asset_id"])
    job = held(_claim(pid, "pipeline"))
    never_sent = spend.reserve(None, pid, 1)["reservation_id"]
    sent = spend.reserve(None, pid, 2)["reservation_id"]
    spend.mark_submitted(None, sent, "xai")
    text = spend.reserve_text(None, pid, 0.25, purpose="qc")["reservation_id"]
    for shot in ("s0", "s1", "s2"):
        storage_shots.set_shot_status(None, pid, shot, "generating")
    # s0: the clip was recorded, and the process died before the take said so.
    take = storage_takes.record_take(None, pid, "s0", status="running")
    clip = storage_assets.record_asset(
        None,
        pid,
        uri="s3://a/1.mp4",
        shot_plan_id="s0",
        metadata={"take_id": take["take_id"]},
        **asset,
    )
    storage_takes.record_take(None, pid, "s1", status="running")  # still at the provider
    assert jobs.recover_expired(None) == []

    _expire(job)
    (closed,) = jobs.recover_expired(None)
    assert closed["production_id"] == pid and _status(job) == ("interrupted", jobs.GONE)
    assert _reservations() == {
        never_sent: ("released", 0),
        sent: ("settled", 2),
        text: ("settled", 0.25),  # a text call keeps no proof that it was not sent
    }
    assert sp.get_production(None, pid)["cost_actual_usd"] == pytest.approx(2.25)
    shots = {
        s["id"]: s["status"]
        for scene in storage_shots.get_shot_plan(None, pid)
        for s in scene["shots"]
    }
    # s2 was being filmed again, so its earlier clip does not count.
    assert shots == {"s0": "generated", "s1": "planned", "s2": "planned", "s3": "planned"}
    first, second = storage_takes.list_takes(None, pid, "s0")
    assert first["take_id"] == old["take_id"] and first["status"] == "running"  # not this job's
    assert (second["status"], second["asset_id"]) == ("succeeded", clip["asset_id"])
    assert [t["status"] for t in storage_takes.list_takes(None, pid, "s1")] == ["failed"]


def test_the_production_says_that_its_run_was_interrupted(client, db, monkeypatch) -> None:
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "dry-run")
    pid = _locked(db)
    url = f"/internal/productions/{pid}"
    seen = client.get(url).json()
    assert seen["running_job"] is None and seen["interrupted_run"] is None
    job = _claim(pid, "pipeline")
    jobs.renew(None, job, step="filming the shots", roles=["DP"])
    running = client.get(url).json()["running_job"]
    assert (running["kind"], running["step"]) == ("pipeline", "filming the shots")
    assert client.get(f"{url}/produce").json()["running"] is True
    assert client.get(f"{url}/shoot").json()["running"] is False
    refused = client.post(f"{url}/shoot", json={"wait": True})
    assert refused.status_code == 409 and "(pipeline)" in refused.json()["detail"]

    # Other processes' work shows on the Agents page.
    payloads = heartbeats._build_non_pod_heartbeat_payloads(
        runtime={"redis_ready": True, "db_ready": True, "protocol_ready": True},
        jobs=storage_job_views.running_jobs(None),
    )
    assert [p.active_mission_ids for p in payloads if p.active_mission_ids] == [[pid]]

    _expire(job)
    jobs.recover_expired(None)
    broken = client.get(url).json()["interrupted_run"]
    assert broken["kind"] == "pipeline" and broken["at"]
    assert broken["message"] == (
        "The last run was interrupted while filming the shots: theStudio stopped unexpectedly."
    )
    assert storage_job_views.run_states(None) == {pid: "interrupted"}
    # Other work in between does not hide it; the next run does.
    jobs.finish(None, _claim(pid, "cleanup"), "finished")
    assert client.get(url).json()["interrupted_run"]["at"] == broken["at"]
    jobs.finish(None, _claim(pid, "pipeline"), "finished")
    assert client.get(url).json()["interrupted_run"] is None


def test_restoring_a_backup_made_during_a_shoot_leaves_nothing_running(
    studio,
    db,
    pg_dsn,
    held,
) -> None:
    pid = _locked(db)
    job = held(_claim(pid, "pipeline"))
    rid = spend.reserve(None, pid, 2)["reservation_id"]
    spend.mark_submitted(None, rid, "gemini")
    storage_shots.set_shot_status(None, pid, "s0", "generating")
    saving = _claim(None, "backup")
    made = backup.create_backup(SETTINGS)
    jobs.finish(None, saving, "finished", result=made)
    # On another PC: none of this happened there.
    with psycopg.connect(pg_dsn) as conn:
        conn.execute("TRUNCATE productions, studio_jobs, studio_spend_reservations CASCADE")
    restoring = _claim(None, "restore")
    backup.restore_backup(SETTINGS, made["name"])

    assert [j["job_id"] for j in storage_job_views.running_jobs(None)] == [restoring.job_id]
    assert jobs.finish(None, restoring, "finished", result={"name": made["name"]})
    assert storage_job_views.running_jobs(None) == []
    assert _status(job)[0] == "interrupted" and _status(saving)[0] == "finished"
    assert _reservations() == {rid: ("settled", 2)}
    assert sp.get_production(None, pid)["cost_actual_usd"] == 2
    assert storage_shots.get_shot_plan(None, pid)[0]["shots"][0]["status"] == "planned"
    assert storage_job_views.last_maintenance(None)["kind"] == "restore"
    _claim(pid, "pipeline")  # and it can carry on


# ---------------------------------------------------------------------------
# The keeper
# ---------------------------------------------------------------------------


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setenv("STUDIO_JOB_HEARTBEAT_SECONDS", "0.1")
    monkeypatch.setenv("STUDIO_JOB_SWEEP_SECONDS", "0.1")
    monkeypatch.setenv("STUDIO_JOB_LEASE_SECONDS", "1")


async def _until(true, seconds: float = 5) -> None:
    deadline = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < deadline
        await asyncio.sleep(0.02)


async def _with_keeper(test) -> None:
    keeper = job_keeper.JobKeeper(lambda: None)
    loop = asyncio.create_task(keeper.run())
    try:
        await test(keeper)
    finally:
        loop.cancel()


def _work(keeper, held, body) -> asyncio.Task[Any]:
    async def run() -> None:
        async with keeper.working(held, str):
            await body()

    held.task = asyncio.create_task(run())
    return held.task


async def _forever() -> None:
    await asyncio.sleep(3600)


@pytest.mark.parametrize("asked_first", [False, True])
def test_a_job_that_is_ending_is_not_taken_for_a_lost_one(
    db, quick, monkeypatch, asked_first
) -> None:
    """Its row is closed while the loop renews the leases: that is its own doing."""
    pid = _locked(db)
    closed, renewing = threading.Event(), threading.Event()
    finish, renew = jobs.finish, jobs.renew

    def slow_finish(*args, **kwargs):
        if asked_first:
            assert renewing.wait(5)
        done = finish(*args, **kwargs)
        closed.set()
        time.sleep(0.3)
        return done

    def late_renew(*args, **kwargs):
        renewing.set()
        assert closed.wait(5)
        return renew(*args, **kwargs)

    async def test() -> None:
        keeper = job_keeper.JobKeeper(lambda: None)
        held = await keeper.claim(pid, "shoot")
        monkeypatch.setattr(jobs, "finish", slow_finish)
        if asked_first:
            monkeypatch.setattr(jobs, "renew", late_renew)
        task = _work(keeper, held, lambda: asyncio.sleep(0))
        if not asked_first:
            await asyncio.to_thread(closed.wait, 5)
        await keeper.renew_all(everything=True)
        await task
        assert not held.lost

    asyncio.run(test())
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT status FROM studio_jobs")
        assert cur.fetchall() == [("finished",)]


def test_a_database_that_is_away_does_not_end_a_run(db, quick, monkeypatch) -> None:
    pid = _locked(db)

    async def test(keeper) -> None:
        held = await keeper.claim(pid, "shoot")
        go_on = asyncio.Event()
        task = _work(keeper, held, go_on.wait)
        connect = jobs.get_connection

        def away():
            raise OSError("no database")

        monkeypatch.setattr(jobs, "get_connection", away)
        await asyncio.sleep(1.5)  # longer than the lease
        assert not task.done()
        go_on.set()
        await task  # the end cannot be written yet
        monkeypatch.setattr(jobs, "get_connection", connect)
        assert _status(held.job)[0] == "running"
        await _until(lambda: _status(held.job)[0] == "finished")

    asyncio.run(_with_keeper(test))


def test_a_run_ends_when_another_process_took_over(db, quick) -> None:
    pid = _locked(db)

    async def test(keeper) -> None:
        held = await keeper.claim(pid, "shoot")
        task = _work(keeper, held, _forever)
        await asyncio.sleep(1.3)  # renewed, so it outlives its first lease
        assert not task.done()
        with jobs.get_connection() as conn:
            conn.execute("UPDATE studio_jobs SET token = token + 1")
        with pytest.raises(asyncio.CancelledError):
            await task
        assert held.lost and not keeper.held

    asyncio.run(_with_keeper(test))


def test_shutting_down_ends_every_job(db, quick, monkeypatch) -> None:
    one, two = _locked(db), _locked(db)
    monkeypatch.setattr(job_keeper, "SETTLE_S", 0.3)

    async def stubborn() -> None:
        with pytest.raises(asyncio.CancelledError):
            await asyncio.sleep(3600)
        await asyncio.sleep(3600)

    async def test(keeper) -> None:
        willing, not_willing = await keeper.claim(one, "shoot"), await keeper.claim(two, "qc")
        _work(keeper, willing, _forever)
        task = _work(keeper, not_willing, stubborn)
        await asyncio.sleep(0.05)
        await keeper.drain(0.1)
        for held in (willing, not_willing):
            assert _status(held.job) == ("interrupted", job_keeper.SHUT_DOWN)
        with pytest.raises(job_keeper.ShuttingDown):
            await keeper.claim(one, "shoot")
        task.cancel()

    asyncio.run(_with_keeper(test))


def test_a_cancelled_shoot_leaves_the_shots_ready_to_film(db, storage, quick, monkeypatch) -> None:
    """The whole engine: cancelled while clips are out, then carried on."""

    async def agrees(**_kwargs):
        return {"flags": []}, "gemini", "test", "r"

    monkeypatch.setattr(llm, "_call_with_agent_system", agrees)
    pid = _locked(db)
    provider = _Provider()
    out = threading.Event()
    make = provider.generate

    async def slow(request):
        result = await make(request)
        if request.kind.value == "video" and not out.is_set():
            out.set()
            await _forever()
        return result

    provider.generate = slow

    async def test(keeper) -> None:
        held = await keeper.claim(pid, "shoot")
        task = _work(
            keeper, held, lambda: shoot.run_shoot(None, pid, {}, registry=_registry(provider))
        )
        await _until(lambda: out.is_set() or task.done())
        assert not task.done(), sp.get_production(None, pid)["metadata"]
        held.cancel(job_keeper.SHUT_DOWN)
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(_with_keeper(test))
    statuses = {
        s["status"] for scene in storage_shots.get_shot_plan(None, pid) for s in scene["shots"]
    }
    assert "generating" not in statuses and "planned" in statuses
    assert all(status != "reserved" for status, _usd in _reservations().values())
    report = asyncio.run(shoot.run_shoot(None, pid, {}, registry=_registry(provider)))
    assert report["status"] == "complete"


def test_settings_that_are_not_seconds_keep_their_default(monkeypatch) -> None:
    monkeypatch.setenv("STUDIO_JOB_LEASE_SECONDS", "a minute")
    assert fence.lease_s() == 60
    monkeypatch.setenv("STUDIO_JOB_LEASE_SECONDS", "0")
    assert fence.lease_s() == 1


# ---------------------------------------------------------------------------
# Threads
# ---------------------------------------------------------------------------


def test_backups_and_downloads_leave_the_database_its_threads() -> None:
    release = threading.Event()

    async def test() -> None:
        work_pools.install(asyncio.get_running_loop())
        slow = [
            asyncio.create_task(pool(release.wait))
            for pool, threads in (
                (work_pools.maintenance, work_pools.MAINTENANCE_THREADS),
                (work_pools.media, work_pools.MEDIA_THREADS),
            )
            for _ in range(threads * 3)
        ]
        await asyncio.sleep(0.05)
        try:
            assert await asyncio.wait_for(asyncio.to_thread(lambda: "saved"), 1) == "saved"
        finally:
            release.set()
        assert all(await asyncio.gather(*slow))

    asyncio.run(test())


def test_context_reaches_the_media_threads() -> None:
    async def test() -> str:
        with activity.for_production("p1"):
            return await work_pools.media(activity.current_production.get)

    assert asyncio.run(test()) == "p1"


def test_sigterm_needs_a_server_to_pass_it_on(monkeypatch) -> None:
    monkeypatch.setattr(job_keeper.signal, "signal", lambda *_a: pytest.fail("installed"))
    job_keeper.drain_on_sigterm(SimpleNamespace(state=SimpleNamespace()))

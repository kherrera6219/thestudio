"""Backups: a copy of the whole studio, and what restoring one does and refuses."""

from __future__ import annotations

import asyncio
import importlib
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

import test_activity_log as activity
from test_activity_log import fresh  # noqa: F401
from test_studio_productions import _make, db, pg_dsn  # noqa: F401

from shared_runtime import audit_chain

backup = importlib.import_module("orchestrator.studio_backup")
object_store = importlib.import_module("orchestrator.object_store")
internal = importlib.import_module("orchestrator.routes.internal")
deps = importlib.import_module("orchestrator.routes._deps")
storage_jobs = importlib.import_module("orchestrator.storage_jobs")
sp = importlib.import_module("orchestrator.storage_productions")

SETTINGS = SimpleNamespace(object_storage_enabled=True)


@pytest.fixture
def studio(db, pg_dsn, tmp_path, monkeypatch):
    """A studio on a real database, with media in memory and an empty backup folder."""
    media = {"studio/a.mp4": b"clip one", "studio/b:odd?.png": b"picture"}
    psycopg = importlib.import_module("psycopg")
    with psycopg.connect(pg_dsn, autocommit=True) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (version text primary key, name text)"
        )
        conn.execute("TRUNCATE schema_migrations")
        conn.execute("INSERT INTO schema_migrations VALUES ('019', 'latest')")
    monkeypatch.setattr(backup, "db_connect", lambda _s: psycopg.connect(pg_dsn, autocommit=True))
    monkeypatch.setenv("STUDIO_BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setattr(object_store, "ensure_bucket", lambda _s: None)
    monkeypatch.setattr(
        object_store, "list_objects", lambda _s: [(k, len(v)) for k, v in media.items()]
    )
    monkeypatch.setattr(
        object_store,
        "open_object",
        lambda _s, key: (
            object_store.OpenObject(iter([media[key]]), None, None, "video/mp4")
            if key in media
            else None
        ),
    )

    def put_file(_s, key, path, content_type):
        assert content_type == "video/mp4"
        media[key] = Path(path).read_bytes()

    monkeypatch.setattr(object_store, "put_file", put_file)
    return SimpleNamespace(media=media, folder=tmp_path / "backups", dsn=pg_dsn)


def _titles() -> set[str]:
    return {p["title"] for p in sp.list_productions(None, limit=200)}


def test_a_backup_brings_everything_back(studio, db) -> None:
    kept = _make(db, title='Kept "as is",\ttab\nand \\N')
    made = backup.create_backup(SETTINGS)
    assert made["media_files"] == 2 and made["with_media"] and made["productions"] >= 1
    before = _titles()

    _make(db, title="Made later")
    sp.update_production(None, kept["production_id"], title="Renamed")
    del studio.media["studio/b:odd?.png"]
    done = backup.restore_backup(SETTINGS, made["name"])

    assert _titles() == before
    assert studio.media["studio/b:odd?.png"] == b"picture" and done["media_added"] == 1
    # New rows still work after a restore, also those with counted numbers.
    _make(db, title="After the restore")
    # The state before the restore is a backup too, and can be brought back.
    names = [b["name"] for b in backup.list_backups()]
    assert set(names) == {made["name"], done["saved_before"]}
    backup.restore_backup(SETTINGS, done["saved_before"])
    assert "Renamed" in _titles() and "Made later" in _titles()


def test_restore_moves_the_counters(studio) -> None:
    psycopg = importlib.import_module("psycopg")
    with psycopg.connect(studio.dsn, autocommit=True) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS zz_counted (id bigserial primary key, note text)")
        try:
            conn.execute("INSERT INTO zz_counted (note) VALUES ('a'), ('b')")
            made = backup.create_backup(SETTINGS)
            conn.execute("TRUNCATE zz_counted RESTART IDENTITY")
            backup.restore_backup(SETTINGS, made["name"])
            row = conn.execute("INSERT INTO zz_counted (note) VALUES ('c') RETURNING id").fetchone()
            assert row[0] == 3
        finally:
            conn.execute("DROP TABLE zz_counted")


@pytest.mark.parametrize("part", ["media", "database"])
def test_a_damaged_backup_changes_nothing(studio, db, part) -> None:
    _make(db, title="Still here")
    made = backup.create_backup(SETTINGS)
    victim = next(p for p in (studio.folder / made["name"] / part).iterdir() if p.stat().st_size)
    victim.write_bytes(b"damaged")
    with pytest.raises(backup.BackupError, match="damaged"):
        backup.restore_backup(SETTINGS, made["name"])
    assert "Still here" in _titles()


def test_a_backup_that_does_not_fit_is_refused(studio, db) -> None:
    made = backup.create_backup(SETTINGS)
    _make(db, title="Not lost")
    path = studio.folder / made["name"] / "manifest.json"
    manifest = json.loads(path.read_text())

    def rewrite(**changes) -> None:
        path.write_text(json.dumps({**manifest, **changes}))

    database = manifest["database"]
    rewrite(database={**database, "schema_version": "999"})
    with pytest.raises(backup.BackupError, match="newer version"):
        backup.restore_backup(SETTINGS, made["name"])
    table = {**database["tables"][0], "columns": ["gone_column"]}
    rewrite(database={**database, "tables": [table]})
    with pytest.raises(backup.BackupError, match="does not fit"):
        backup.restore_backup(SETTINGS, made["name"])
    outside = {**manifest["media"][0], "file": "../../../secret"}
    rewrite(media=[outside])
    with pytest.raises(backup.BackupError, match="damaged"):
        backup.restore_backup(SETTINGS, made["name"])
    rewrite(format=99)
    with pytest.raises(backup.BackupError, match="format"):
        backup.restore_backup(SETTINGS, made["name"])
    path.write_text("{")
    assert backup.list_backups() == []
    for name in ("../x", "studio-backup-20200101-000000"):
        with pytest.raises(backup.BackupError, match="no backup"):
            backup.restore_backup(SETTINGS, name)
    assert "Not lost" in _titles()


def test_an_unfinished_backup_leaves_nothing(studio, monkeypatch) -> None:
    monkeypatch.setattr(
        backup.shutil, "disk_usage", lambda _p: SimpleNamespace(free=1000, total=1, used=1)
    )
    with pytest.raises(backup.BackupError, match="not enough disk space"):
        backup.create_backup(SETTINGS)
    assert list(studio.folder.iterdir()) == [] and backup.list_backups() == []

    blocked = studio.folder / "file"
    blocked.write_text("")
    monkeypatch.setenv("STUDIO_BACKUP_DIR", str(blocked / "inside"))
    with pytest.raises(backup.BackupError, match="can't write"):
        backup.create_backup(SETTINGS)


def test_the_console_is_shown_the_folder_on_the_pc(monkeypatch) -> None:
    monkeypatch.delenv("STUDIO_BACKUP_DIR", raising=False)
    monkeypatch.setenv("STUDIO_OUTPUT_HOST_ROOT", "C:\\Users\\k\\output")
    assert backup.shown_folder() == "C:\\Users\\k\\output\\backups"
    monkeypatch.delenv("STUDIO_OUTPUT_HOST_ROOT")
    assert backup.shown_folder() == str(Path(backup.DEFAULT_FOLDER))


def test_backups_run_in_the_background_one_at_a_time(db, monkeypatch) -> None:
    app = FastAPI()
    app.include_router(internal.router)
    app.dependency_overrides[deps.MAINTENANCE_AUTH_DEP.dependency] = lambda: None
    app.state.settings = SETTINGS
    pid = _make(db)["production_id"]
    shoot = storage_jobs.claim(None, pid, "shoot", owner="another process")
    monkeypatch.setattr(backup, "list_backups", list)
    outcome: list = [None]

    def work(*_args):
        time.sleep(0.05)
        if outcome[0]:
            raise outcome[0]
        return {"name": "n"}

    monkeypatch.setattr(backup, "create_backup", work)
    monkeypatch.setattr(backup, "restore_backup", work)

    async def talk() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:

            async def finished() -> dict:
                await app.state.maintenance_task
                return (await client.get("/internal/maintenance/backups")).json()["job"]

            started = await client.post("/internal/maintenance/backup")
            assert started.status_code == 202 and started.json()["status"] == "running"
            assert (await client.post("/internal/maintenance/backup")).status_code == 409
            assert (await finished())["status"] == "finished"

            restore = {"name": "studio-backup-20261225-000000"}
            busy = await client.post("/internal/maintenance/restore", json=restore)
            assert busy.status_code == 409
            storage_jobs.finish(None, shoot, "finished")
            assert (
                await client.post("/internal/maintenance/restore", json=restore)
            ).status_code == 202
            # No production may start while the database is being replaced.
            routes = importlib.import_module("orchestrator.routes.productions._jobs")
            with pytest.raises(routes.HTTPException, match="being restored"):
                await routes.claim(app, pid, "shoot")
            await finished()

            outcome[0] = backup.BackupError("no space")
            await client.post("/internal/maintenance/backup")
            assert (await finished())["error"] == "no space"
            outcome[0] = OSError("password=secret")
            await client.post("/internal/maintenance/backup")
            job = await finished()
            assert job["status"] == "failed" and "secret" not in job["error"]

    asyncio.run(talk())


def test_list_objects_reads_every_page(monkeypatch) -> None:
    pages = [{"Contents": [{"Key": "a", "Size": 1}]}, {}, {"Contents": [{"Key": "b", "Size": 2}]}]
    client = SimpleNamespace(
        get_paginator=lambda _n: SimpleNamespace(paginate=lambda Bucket: iter(pages))
    )
    monkeypatch.setattr(object_store, "ensure_bucket", lambda _s: None)
    monkeypatch.setattr(object_store, "_s3_client", lambda _s: client)
    settings = SimpleNamespace(object_storage_bucket="studio")
    assert object_store.list_objects(settings) == [("a", 1), ("b", 2)]


# ---------------------------------------------------------------------------
# The activity log
# ---------------------------------------------------------------------------


def test_a_restore_keeps_what_was_logged_since(fresh, studio, db) -> None:
    pid = _make(db)["production_id"]
    sp.lock_production_brief(None, pid, cost_estimate_usd=5, cost_cap_usd=9)
    made = backup.create_backup(SETTINGS)
    activity._wait_for_a_cap(fresh, pid)
    sp.approve_estimate(None, pid, cost_cap_usd=99)
    backup.restore_backup(SETTINGS, made["name"])

    assert sp.get_production(None, pid)["cost_cap_usd"] == 9
    assert activity._actions() == ["log_started", "brief_locked", "cap_approved", "restored"]
    last = activity._entries()[-1]["detail"]
    assert last["backup"] == made["name"] and last["carried_over"] == 0
    found = activity.log.verify(None)
    assert found["state"] == "verified" and not found["notes"], found


def test_a_restore_after_a_loss_brings_the_old_log_along(fresh, studio, db, pg_dsn) -> None:
    pid = _make(db)["production_id"]
    sp.lock_production_brief(None, pid, cost_estimate_usd=5, cost_cap_usd=9)
    old = activity._entries()
    made = backup.create_backup(SETTINGS)
    activity._empty(pg_dsn)  # a new PC, or a lost database
    activity.log.record(None, "spend_settings")
    for _again in range(2):
        backup.restore_backup(SETTINGS, made["name"])
        carried = [
            e["detail"]["entry"] for e in activity._entries() if e["action"] == "carried_over"
        ]
        assert carried == old  # whole, and once
        assert audit_chain.check_chain(carried).problems == []
    assert [e["detail"]["entry"]["action"] for e in activity._entries(pid)] == ["brief_locked"]
    assert activity.log.verify(None)["state"] == "verified"


def test_a_backup_from_before_the_log_still_restores(fresh, studio, db) -> None:
    _make(db, title="From before")
    made = backup.create_backup(SETTINGS)
    path = studio.folder / made["name"] / "manifest.json"
    manifest = json.loads(path.read_text())
    tables = manifest["database"]["tables"]
    manifest["database"]["tables"] = [t for t in tables if t["table"] not in activity.log.TABLES]
    path.write_text(json.dumps(manifest))
    for table in activity.log.TABLES:
        (studio.folder / made["name"] / "database" / f"{table}.copy").unlink()
    activity._write(1)
    backup.restore_backup(SETTINGS, made["name"])
    assert activity._actions() == ["log_started", "note_added", "restored"]
    assert activity.log.verify(None)["state"] == "verified"


def test_a_changed_log_in_a_backup_is_not_mixed_in(fresh, studio, db, pg_dsn) -> None:
    activity._write(2)
    activity._as_owner(fresh, "UPDATE studio_audit SET actor = 'x' WHERE seq = 2")
    made = backup.create_backup(SETTINGS)
    activity._empty(pg_dsn)
    backup.restore_backup(SETTINGS, made["name"])
    assert activity._actions() == ["log_started", "restored"]
    assert activity._entries()[-1]["detail"]["log_problem"] == "entry 2 was changed"

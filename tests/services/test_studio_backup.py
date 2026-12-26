"""Backups: a copy of the whole studio, and what restoring one does and refuses."""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import json
import os
import shutil
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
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
backup_database = importlib.import_module("orchestrator.backup_database")
backup_files = importlib.import_module("orchestrator.backup_files")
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
    for module in (backup, backup_database):
        monkeypatch.setattr(
            module, "db_connect", lambda _s: psycopg.connect(pg_dsn, autocommit=True)
        )
    monkeypatch.setenv("STUDIO_BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setattr(object_store, "ensure_bucket", lambda _s: None)
    monkeypatch.setattr(
        object_store,
        "list_stored",
        lambda _s: [object_store.Stored(k, len(v), str(hash(v))) for k, v in media.items()],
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


# ---------------------------------------------------------------------------
# Media once, and how long backups stay
# ---------------------------------------------------------------------------


def _pool(studio) -> set[str]:
    return {p.name for p in (studio.folder / backup_files.POOL).glob("??/*")}


def _as_format_1(studio, name: str) -> None:
    """The backup as versions before 2026-12-26 wrote it: its media inside, under numbers."""
    folder = studio.folder / name
    path = folder / "manifest.json"
    manifest = json.loads(path.read_text())
    (folder / "media").mkdir()
    media = []
    for number, item in enumerate(manifest["media"], start=1):
        data = (
            studio.folder / backup_files.POOL / item["sha256"][:2] / item["sha256"]
        ).read_bytes()
        (folder / "media" / f"{number:06d}").write_bytes(data)
        kept = {k: item[k] for k in ("key", "content_type", "bytes", "sha256")}
        media.append({"file": f"{number:06d}", **kept})
    for new in ("scheduled", "added_bytes"):
        del manifest[new]
    path.write_text(json.dumps({**manifest, "format": 1, "media": media}))
    shutil.rmtree(studio.folder / backup_files.POOL)


def test_a_second_backup_adds_only_new_files(studio, monkeypatch) -> None:
    first = backup.create_backup(SETTINGS)
    studio.media |= {"studio/new.mp4": b"a new clip", "studio/twin.mp4": b"clip one"}
    read: list[str] = []
    real = object_store.open_object
    monkeypatch.setattr(object_store, "open_object", lambda s, k: read.append(k) or real(s, k))
    second = backup.create_backup(SETTINGS)
    # What the pool has is not even read again; two equal files take the space of one.
    assert read == ["studio/new.mp4", "studio/twin.mp4"] and len(_pool(studio)) == 3
    assert (first["media_files"], second["media_files"]) == (2, 4)
    database = sum(p.stat().st_size for p in (studio.folder / second["name"]).rglob("*.copy"))
    assert second["added_bytes"] == database + len(b"a new clip")
    assert second["bytes"] == database + 10 + 8 + 8 + 7

    # A file that was written again under its key, and one that the pool lost, are copied.
    studio.media["studio/a.mp4"] = b"clip two"
    lost = hashlib.sha256(b"a new clip").hexdigest()
    (studio.folder / backup_files.POOL / lost[:2] / lost).unlink()
    read.clear()
    backup.create_backup(SETTINGS)
    assert read == ["studio/a.mp4", "studio/new.mp4"] and lost in _pool(studio)

    studio.media.clear()
    backup.restore_backup(SETTINGS, second["name"])
    assert studio.media["studio/twin.mp4"] == studio.media["studio/a.mp4"] == b"clip one"


def test_a_backup_from_before_the_pool_still_restores(studio, db) -> None:
    _make(db, title="From an old version")
    made = backup.create_backup(SETTINGS)
    _as_format_1(studio, made["name"])
    listed = backup.list_backups()
    assert listed == [{**made, "kind": "manual", "added_bytes": made["bytes"]}]
    before = _titles()
    _make(db, title="Later")
    studio.media.clear()
    assert backup.restore_backup(SETTINGS, made["name"])["media_added"] == 2
    assert _titles() == before and studio.media["studio/a.mp4"] == b"clip one"
    # And the next backup beside it fills a pool of its own, without touching it.
    backup.create_backup(SETTINGS)
    assert (
        len(_pool(studio)) == 2
        and len(list((studio.folder / made["name"] / "media").iterdir())) == 2
    )


def test_a_backup_before_an_update_reads_in_the_older_app(studio) -> None:
    name = backup.before_update(SETTINGS, "019", "020")
    manifest = json.loads((studio.folder / name / "manifest.json").read_text())
    assert manifest["format"] == 1 and manifest["media"] == []


def _fake(studio, day: datetime, kind: str = "scheduled", media: str = "") -> str:
    """A backup of another day, without going through its making."""
    prefix = "backup" if kind in {"scheduled", "manual"} else kind.replace("_", "-")
    name = f"studio-{prefix}-{day:%Y%m%d-%H%M%S}"
    folder = studio.folder / name
    folder.mkdir(parents=True)
    listed = []
    if media:
        sha = hashlib.sha256(media.encode()).hexdigest()
        place = studio.folder / backup_files.POOL / sha[:2] / sha
        place.parent.mkdir(parents=True, exist_ok=True)
        place.write_text(media)
        written = (day - timedelta(days=2)).timestamp()
        os.utime(place, (written, written))
        listed = [
            {"key": media, "bytes": len(media), "sha256": sha, "etag": "x", "content_type": ""}
        ]
    manifest = {
        "format": 2,
        "created_at": day.isoformat(),
        "with_media": True,
        "scheduled": kind == "scheduled",
        "database": {"schema_version": "019", "tables": []},
        "media": listed,
    }
    (folder / "manifest.json").write_text(json.dumps(manifest))
    return name


NOW = datetime(2026, 12, 26, 9, tzinfo=UTC)


def test_seven_days_and_four_weeks_stay(studio) -> None:
    days = {n: _fake(studio, NOW - timedelta(days=n), media=f"m{n}") for n in range(60)}
    twice = _fake(studio, NOW - timedelta(hours=3), media="same day, earlier")
    by_hand = _fake(studio, NOW - timedelta(days=300), "manual", media="by hand")
    updates = [_fake(studio, NOW - timedelta(days=100 + n), "before_update") for n in range(5)]
    recent = _fake(studio, NOW - timedelta(days=20), "before_restore")

    removed = backup.prune(now=NOW)
    left = {b["name"] for b in backup.list_backups()}
    kept_days = [n for n, name in days.items() if name in left]
    assert kept_days[:7] == [0, 1, 2, 3, 4, 5, 6] and len(kept_days) == 11
    weeks = [(NOW - timedelta(days=n)).isocalendar()[:2] for n in kept_days[7:]]
    assert len(set(weeks)) == 4 and kept_days[-1] < 40
    assert twice not in left and by_hand in left and recent in left
    assert left >= set(updates[:3]) and not left & set(updates[3:])
    # Exactly the media that some manifest still names.
    assert len(_pool(studio)) == 11 + 1
    assert removed == {"backups": 60 - 11 + 1 + 2, "files": 50}
    assert backup.prune(now=NOW) == {"backups": 0, "files": 0}


def test_pruning_every_day_reaches_back_four_weeks_too() -> None:
    """What one day removes must not be what a later day needs as its weekly backup."""
    left: list[tuple[str, datetime]] = []
    for n in range(100):
        left.append((f"day {n}", NOW + timedelta(days=n)))
        kept = backup._by_day_and_week(left, backup.KEEP_DAILY, backup.KEEP_WEEKLY)
        left = [item for item in left if item[0] in kept]
        if n > 45:
            ages = [(NOW + timedelta(days=n) - at).days for _name, at in left]
            assert len(ages) == 11 and 28 <= max(ages) <= 34, ages


def test_a_pc_that_was_off_for_months_keeps_its_backups(studio) -> None:
    names = {_fake(studio, NOW - timedelta(days=200 + n)) for n in range(5)}
    backup.prune(now=NOW)
    assert {b["name"] for b in backup.list_backups()} == names


def test_pruning_can_break_off_and_never_guesses(studio, monkeypatch) -> None:
    for n in range(12):
        _fake(studio, NOW - timedelta(days=n), media=f"m{n}")
    fresh = _fake(studio, NOW - timedelta(days=40), media="being copied back")
    shutil.rmtree(studio.folder / fresh)
    sha = hashlib.sha256(b"being copied back").hexdigest()
    os.utime(studio.folder / backup_files.POOL / sha[:2] / sha, (NOW.timestamp(), NOW.timestamp()))

    # The PC goes off right after the first old backup lost its name.
    def off(*_args, **_kwargs):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(backup.shutil, "rmtree", off)
        with pytest.raises(KeyboardInterrupt):
            backup.prune(now=NOW)
    assert len(backup.list_backups()) == 11 and len(_pool(studio)) == 13

    # A manifest that can't be read may name any file, so none is removed.
    damaged = studio.folder / _fake(studio, NOW - timedelta(days=1, hours=1)) / "manifest.json"
    damaged.write_text("{")
    backup.prune(now=NOW)
    assert len(_pool(studio)) == 13
    shutil.rmtree(damaged.parent)
    backup.prune(now=NOW)
    # Everything needed is there, and a file that arrived just now is left alone.
    for item in backup.list_backups():
        manifest = json.loads((studio.folder / item["name"] / "manifest.json").read_text())
        assert {m["sha256"] for m in manifest["media"]} <= _pool(studio)
    assert sha in _pool(studio) and len(_pool(studio)) == len(backup.list_backups()) + 1


def test_a_backup_stops_when_the_studio_does(studio) -> None:
    stop = threading.Event()
    stop.set()
    token = backup_files.stop_signal.set(stop)
    try:
        with pytest.raises(backup_files.BackupError, match="shut down"):
            backup.create_backup(SETTINGS)
    finally:
        backup_files.stop_signal.reset(token)
    assert list(studio.folder.iterdir()) == []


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
    place = studio.folder / (backup_files.POOL if part == "media" else made["name"])
    victim = next(
        p for p in place.rglob("*") if p.is_file() and p.suffix != ".json" and p.stat().st_size
    )
    victim.write_bytes(b"damaged")
    with pytest.raises(backup_files.BackupError, match="damaged"):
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
    with pytest.raises(backup_files.BackupError, match="newer version"):
        backup.restore_backup(SETTINGS, made["name"])
    table = {**database["tables"][0], "columns": ["gone_column"]}
    rewrite(database={**database, "tables": [table]})
    with pytest.raises(backup_files.BackupError, match="does not fit"):
        backup.restore_backup(SETTINGS, made["name"])
    for outside in ({"sha256": "../../../secret"}, {"sha256": "a" * 64}):
        rewrite(media=[{**manifest["media"][0], **outside}])
        with pytest.raises(backup_files.BackupError, match="damaged"):
            backup.restore_backup(SETTINGS, made["name"])
    rewrite(format=1, media=[{**manifest["media"][0], "file": "../../../secret"}])
    with pytest.raises(backup_files.BackupError, match="damaged"):
        backup.restore_backup(SETTINGS, made["name"])
    rewrite(format=99)
    with pytest.raises(backup_files.BackupError, match="format"):
        backup.restore_backup(SETTINGS, made["name"])
    path.write_text("{")
    assert backup.list_backups() == []
    for name in ("../x", "studio-backup-20200101-000000"):
        with pytest.raises(backup_files.BackupError, match="no backup"):
            backup.restore_backup(SETTINGS, name)
    assert "Not lost" in _titles()


def test_an_unfinished_backup_leaves_nothing(studio, monkeypatch) -> None:
    monkeypatch.setattr(
        backup.shutil, "disk_usage", lambda _p: SimpleNamespace(free=1000, total=1, used=1)
    )
    with pytest.raises(backup_files.BackupError, match="not enough disk space"):
        backup.create_backup(SETTINGS)
    assert list(studio.folder.iterdir()) == [] and backup.list_backups() == []

    blocked = studio.folder / "file"
    blocked.write_text("")
    monkeypatch.setenv("STUDIO_BACKUP_DIR", str(blocked / "inside"))
    with pytest.raises(backup_files.BackupError, match="can't write"):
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

            outcome[0] = backup_files.BackupError("no space")
            await client.post("/internal/maintenance/backup")
            assert (await finished())["error"] == "no space"
            outcome[0] = OSError("password=secret")
            await client.post("/internal/maintenance/backup")
            job = await finished()
            assert job["status"] == "failed" and "secret" not in job["error"]

    asyncio.run(talk())


def test_list_objects_reads_every_page(monkeypatch) -> None:
    pages = [
        {"Contents": [{"Key": "a", "Size": 1, "ETag": '"aa"'}]},
        {},
        {"Contents": [{"Key": "b", "Size": 2}]},
    ]
    client = SimpleNamespace(
        get_paginator=lambda _n: SimpleNamespace(paginate=lambda Bucket: iter(pages))
    )
    monkeypatch.setattr(object_store, "ensure_bucket", lambda _s: None)
    monkeypatch.setattr(object_store, "_s3_client", lambda _s: client)
    settings = SimpleNamespace(object_storage_bucket="studio")
    assert object_store.list_objects(settings) == [("a", 1), ("b", 2)]
    assert object_store.list_stored(settings)[0] == ("a", 1, "aa")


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

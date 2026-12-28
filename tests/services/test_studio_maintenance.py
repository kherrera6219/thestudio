"""The studio looks after itself: daily backups, restore tests and clean-ups that run once.

Each test has its own PostgreSQL database, made by the app's own migrations, and works in it
as the studio's limited account. Media is in memory.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import json
import os
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

from test_studio_productions import GOOD_BRIEF, pg_dsn  # noqa: F401

backup = importlib.import_module("orchestrator.studio_backup")
backup_database = importlib.import_module("orchestrator.backup_database")
backup_files = importlib.import_module("orchestrator.backup_files")
core = importlib.import_module("orchestrator.storage_core")
database_setup = importlib.import_module("orchestrator.database_setup")
jobs = importlib.import_module("orchestrator.storage_jobs")
storage_job_views = importlib.import_module("orchestrator.storage_job_views")
keeper = importlib.import_module("orchestrator.job_keeper")
log = importlib.import_module("orchestrator.storage_audit")
maintenance = importlib.import_module("orchestrator.studio_maintenance")
media_cleanup = importlib.import_module("orchestrator.studio_storage")
object_store = importlib.import_module("orchestrator.object_store")
restore_test = importlib.import_module("orchestrator.studio_restore_test")
studio_deletion = importlib.import_module("orchestrator.studio_deletion")
studio_files = importlib.import_module("orchestrator.studio_files")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
upkeep = importlib.import_module("orchestrator.storage_upkeep")

ALWAYS = ["backup", "restore_test", "trash", "history"]


class Studio:
    """One database and its media; ``app()`` is an orchestrator process on it."""

    def __init__(self, dsn: str, settings: Any, media: dict[str, bytes], folder: Path) -> None:
        self.dsn, self.settings, self.media, self.folder = dsn, settings, media, folder

    def app(self) -> Any:
        return SimpleNamespace(
            state=SimpleNamespace(settings=self.settings, job_keeper=None, db_ready=True)
        )

    def sql(self, statement: str, *params: Any) -> list[Any]:
        with psycopg.connect(self.dsn, autocommit=True) as conn:
            cur = conn.execute(statement, params)
            return cur.fetchall() if cur.description else []

    def run(self) -> list[str]:
        """What one look at the schedule runs."""
        return asyncio.run(maintenance.run_due(self.app()))

    def later(self, **delta: float) -> None:
        """Time passes: every time in the record moves back."""
        self.sql(
            "UPDATE studio_upkeep SET last_started_at = last_started_at - %(d)s, "
            "last_ok_at = last_ok_at - %(d)s, failed_at = failed_at - %(d)s, "
            "next_try_at = next_try_at - %(d)s".replace("%(d)s", "%s::interval"),
            *[timedelta(**delta)] * 4,
        )

    def task(self, name: str) -> dict[str, Any]:
        tasks = maintenance.overview(self.settings)["tasks"]
        return next(task for task in tasks if task["task"] == name)

    def wait_s(self, name: str) -> float:
        return self.sql(
            "SELECT extract(epoch FROM next_try_at - clock_timestamp()) FROM studio_upkeep "
            "WHERE task = %s",
            name,
        )[0][0]

    def film(self, title: str = "Paper Boat", delivered: datetime | None = None) -> str:
        pid = sp.create_production(None, title=title, brief=dict(GOOD_BRIEF))["production_id"]
        if delivered:
            review = {"decision": "approve", "at": delivered.isoformat()}
            self.sql(
                "UPDATE productions SET status = 'delivered', metadata_json = %s WHERE "
                "production_id = %s",
                json.dumps({"reviews": [review]}),
                pid,
            )
        return pid

    def take(self, pid: str, name: str, kind: str = "master") -> str:
        """A stored file of a film. Only the newest master of a film is still in use."""
        key = f"{pid}/{name}"
        self.media[key] = f"{pid} {name}".encode()
        asset = storage_assets.record_asset(
            None,
            pid,
            kind=kind,
            uri=f"s3://studio/{key}",
            role="master",
            metadata={"bytes": len(self.media[key])},
        )
        return str(asset["asset_id"])

    def actions(self) -> list[str]:
        entries = log.list_entries(None, limit=200)["entries"][::-1]
        return [entry["action"] for entry in entries if entry["action"] != "log_started"]


@pytest.fixture
def studio(pg_dsn, tmp_path, monkeypatch):
    name = f"studio_upkeep_{os.getpid()}"
    server = pg_dsn.rsplit(" dbname=", 1)[0]
    dsn, role = f"{server} dbname={name}", f"{name}_app"
    with psycopg.connect(pg_dsn, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {name}")
    media = {"studio/a.mp4": b"clip one", "studio/b.png": b"picture"}
    monkeypatch.setenv("STUDIO_BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setenv("APPROVAL_HMAC_SECRET", "seals the log")
    monkeypatch.delenv("STUDIO_STORAGE_POLICY_JSON", raising=False)
    monkeypatch.setattr(object_store, "ensure_bucket", lambda _s: None)
    monkeypatch.setattr(
        object_store,
        "list_stored",
        lambda _s: [
            object_store.Stored(k, len(v), hashlib.sha256(v).hexdigest()) for k, v in media.items()
        ],
    )
    monkeypatch.setattr(
        object_store,
        "open_object",
        lambda _s, key: object_store.OpenObject(iter([media[key]]), None, None, "video/mp4"),
    )
    monkeypatch.setattr(object_store, "delete_object", lambda _s, key: media.pop(key, None))
    monkeypatch.setattr(
        object_store,
        "list_prefix",
        lambda _s, prefix: [(k, len(v)) for k, v in media.items() if k.startswith(prefix)],
    )
    settings = SimpleNamespace(
        migration_postgres_url=dsn,
        postgres_url=f"{dsn} user={role} password=for-tests-only",
        db_pool_min_size=1,
        db_pool_max_size=5,
        audit_retention_days=90,
        object_storage_enabled=True,
    )
    database_setup.ensure_db_schema(settings)
    core.close_connection_pool()
    core.init_connection_pool(settings)
    yield Studio(dsn, settings, media, tmp_path / "backups")
    core.close_connection_pool()
    with psycopg.connect(pg_dsn, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        admin.execute(f"DROP ROLE IF EXISTS {role}")


def _tests_left(studio) -> list[str]:
    prefix = r"studio\_restore\_test\_%"
    rows = studio.sql("SELECT datname FROM pg_database WHERE datname LIKE %s", prefix)
    own = _own_prefix(studio)
    return [row[0] for row in rows if row[0].startswith(own)]


def _own_prefix(studio) -> str:
    with psycopg.connect(studio.dsn) as conn, conn.cursor() as cur:
        return restore_test._own_prefix(cur)


# ---------------------------------------------------------------------------
# The schedule
# ---------------------------------------------------------------------------


def test_a_missed_day_is_made_up_once(studio) -> None:
    studio.film()
    assert studio.run() == ALWAYS
    assert studio.run() == []
    shown = maintenance.overview(studio.settings)
    assert [t["task"] for t in shown["tasks"]] == ALWAYS and shown["on"] and not shown["waiting"]
    assert all(t["last_ok_at"] and t["next_run_at"] and not t["error"] for t in shown["tasks"])
    [made] = backup.list_backups()
    assert made["kind"] == "scheduled"
    assert studio.task("restore_test")["result"]["name"] == made["name"]
    # Entries by the studio itself: nobody pressed anything.
    assert studio.actions() == [
        "backup_started",
        "backup_finished",
        "restore_test_started",
        "restore_test_finished",
    ]
    assert {e["actor"] for e in log.list_entries(None)["entries"]} == {"the studio"}

    # The PC was off for three days: one backup, not three, and the weekly test waits.
    studio.later(days=3)
    assert studio.run() == ["backup", "trash", "history"]
    assert studio.run() == [] and studio.actions().count("backup_finished") == 2
    # In truth both were made today, and one backup of each day is kept.
    assert [b["name"] for b in backup.list_backups()] != [made["name"]]
    # Always on, the next one starts before the newest is a day old.
    assert 21 * 3600 < studio.wait_s("backup") < 23 * 3600


def test_two_processes_run_it_once(studio) -> None:
    async def both() -> list[list[str]]:
        # The second one looks while the first works, and again right after it.
        first, second = studio.app(), studio.app()
        looks = [maintenance.run_due(app) for app in (first, second, first, second)]
        return await asyncio.gather(*looks)

    ran = [name for names in asyncio.run(both()) for name in names]
    assert sorted(ran) == sorted(ALWAYS)
    assert len(backup.list_backups()) == 1 and studio.actions().count("backup_started") == 1


def test_the_race_for_a_task_has_one_winner(studio) -> None:
    """Both found it due; the lock decides, and the loser leaves no trace."""
    studio.run()
    studio.later(days=1)
    before = studio.actions()
    job = jobs.claim(None, None, "upkeep", owner="a", only_if=lambda c: upkeep.take(c, "history"))
    jobs.finish(None, job, "finished")
    with pytest.raises(jobs.NotNeeded):
        jobs.claim(None, None, "upkeep", owner="b", only_if=lambda c: upkeep.take(c, "history"))
    assert storage_job_views.running_jobs(None) == [] and studio.actions() == before


def test_nothing_starts_while_a_film_is_worked_on(studio, monkeypatch) -> None:
    pid = studio.film()
    shoot = jobs.claim(None, pid, "shoot", owner="another process")
    assert studio.run() == [] and backup.list_backups() == []
    assert maintenance.overview(studio.settings)["waiting"]
    jobs.finish(None, shoot, "finished")

    # A shoot that starts during the backup keeps the rest waiting, not the shoot.
    real = backup.create_backup

    def meanwhile(*args, **kwargs):
        jobs.claim(None, pid, "shoot", owner="another process")
        return real(*args, **kwargs)

    monkeypatch.setattr(backup, "create_backup", meanwhile)
    assert studio.run() == ["backup"]


def test_a_failure_shows_and_is_tried_again_with_pauses(studio, monkeypatch) -> None:
    real, problem = backup.create_backup, backup_files.BackupError("not enough disk space")

    def fails(*_args, **_kwargs):
        raise problem

    monkeypatch.setattr(backup, "create_backup", fails)
    waits = []
    for _again in range(6):
        assert "backup" in studio.run() and "backup" not in studio.run()
        waits.append(round(studio.wait_s("backup") / 60))
        studio.later(hours=7)
    assert waits == [30, 60, 120, 240, 360, 360]
    failed = studio.task("backup")
    assert failed["error"] == "not enough disk space" and failed["failed_at"]
    assert failed["last_ok_at"] is None

    problem = OSError("password=secret")
    studio.run()
    assert "secret" not in studio.task("backup")["error"]
    # A person's own backup worked, so there is nothing left to warn about.
    monkeypatch.setattr(backup, "create_backup", real)

    async def by_hand() -> None:
        app = studio.app()

        async def work() -> dict[str, Any]:
            return await asyncio.to_thread(backup.create_backup, studio.settings)

        await (await maintenance.begin(app, "backup", work))

    asyncio.run(by_hand())
    assert studio.task("backup")["error"] is None
    assert [b["kind"] for b in backup.list_backups()] == ["manual"]


def test_a_power_cut_shows_and_is_tried_again(studio, monkeypatch) -> None:
    monkeypatch.setattr(jobs, "lease_s", lambda: 0.2)
    take = {"only_if": lambda cur: upkeep.take(cur, "backup")}
    jobs.claim(None, None, "backup", owner="the PC that went off", **take)
    assert studio.task("backup")["error"] is None and studio.task("backup")["running"]
    asyncio.run(asyncio.sleep(0.3))
    assert "backup" not in studio.run()  # not at once, or a crash would repeat for ever
    assert "cut short" in studio.task("backup")["error"]
    studio.later(minutes=31)
    assert "backup" in studio.run() and studio.task("backup")["error"] is None


def test_shutting_down_ends_a_backup(studio, monkeypatch) -> None:
    started = threading.Event()

    def slow(*_args, **_kwargs):
        started.set()
        for _second in range(100):
            backup_files.go_on()
            time.sleep(0.05)
        raise AssertionError("it was not stopped")

    monkeypatch.setattr(backup, "create_backup", slow)

    async def talk() -> None:
        app = studio.app()
        looking = asyncio.create_task(maintenance.run_due(app))
        await asyncio.to_thread(started.wait, 10)
        await keeper.keeper(app).drain(0)
        assert await looking == ["backup"]  # and nothing after it

    asyncio.run(talk())
    assert (
        studio.actions()[-1] == "backup_interrupted" and storage_job_views.running_jobs(None) == []
    )


def test_the_schedule_waits_after_a_start_and_can_be_off(studio, monkeypatch) -> None:
    looked: list[Any] = []

    async def look(app: Any) -> list[str]:
        looked.append(app)
        return []

    monkeypatch.setattr(maintenance, "run_due", look)

    async def for_a_moment(app: Any) -> None:
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(maintenance.loop(app), 0.1)

    asyncio.run(for_a_moment(studio.app()))
    assert looked == []  # three minutes, unless set otherwise
    monkeypatch.setenv("STUDIO_UPKEEP_DELAY_SECONDS", "0")
    away = studio.app()
    away.state.db_ready = False
    asyncio.run(for_a_moment(away))
    assert looked == []
    asyncio.run(for_a_moment(studio.app()))
    assert len(looked) == 1
    monkeypatch.setenv("STUDIO_UPKEEP", "off")
    asyncio.run(maintenance.loop(studio.app()))
    assert not maintenance.overview(studio.settings)["on"]


def test_the_trash_is_emptied(studio, monkeypatch) -> None:
    gone, waits = (
        sp.create_production(studio.settings, title=title, brief={})["production_id"]
        for title in ("Old", "New")
    )
    for pid in (gone, waits):
        studio_deletion.move_to_trash(studio.settings, pid)
        studio.media[f"{studio_files.ROOT}{pid}/clip.mp4"] = b"clip"
    studio.sql(f"UPDATE productions SET deleted_at = now() - interval '31 days' "
               f"WHERE production_id = '{gone}'")  # fmt: skip
    assert "trash" in asyncio.run(maintenance.run_due(studio.app()))
    # The files too, although the upkeep itself is a job on the whole studio.
    assert [key for key in studio.media if gone in key] == []
    assert [key for key in studio.media if waits in key]
    left = {str(row[0]) for row in studio.sql("SELECT production_id FROM productions")}
    assert waits in left and gone not in left


def test_a_failing_store_is_reported_and_tried_again(studio, monkeypatch) -> None:
    report = {"productions": 0, "files": 0, "failed": 1, "more": False}
    monkeypatch.setattr(studio_deletion, "purge_expired", lambda _s: report)
    with pytest.raises(backup_files.BackupError):
        asyncio.run(maintenance._empty_trash(studio.app()))


# ---------------------------------------------------------------------------
# Restore tests
# ---------------------------------------------------------------------------


def _rows(studio) -> dict[str, int]:
    tables = studio.sql(
        "SELECT relname FROM pg_class WHERE relkind = 'r' AND relnamespace = 'public'::regnamespace"
    )
    return {t: studio.sql(f"SELECT count(*) FROM {t}")[0][0] for (t,) in tables}


def test_a_restore_test_checks_everything_and_touches_nothing(studio, monkeypatch) -> None:
    pid = studio.film("Tested")
    sp.lock_production_brief(None, pid, cost_estimate_usd=5, cost_cap_usd=9)
    made = backup.create_backup(studio.settings)
    studio.film("Made later")
    left_over = f"{_own_prefix(studio)}20260101000000_abcdef"
    studio.sql(f"CREATE DATABASE {left_over}")
    before = _rows(studio)
    seen: dict[str, Any] = {}
    real = backup_database.load_database

    def look(settings, *args):
        rows = real(settings, *args)
        with core.db_connect(settings) as conn:
            seen["db"] = conn.info.dbname
            seen["titles"] = [r[0] for r in conn.execute("SELECT title FROM productions")]
            app = psycopg.conninfo.conninfo_to_dict(studio.settings.postgres_url)["user"]
            seen["open"] = conn.execute(
                "SELECT has_database_privilege(%s, current_database(), 'CONNECT')", (app,)
            ).fetchone()[0]
        return rows

    monkeypatch.setattr(backup_database, "load_database", look)
    found = restore_test.run(studio.settings)
    assert found["name"] == made["name"] and found["media_checked"] == found["media_files"] == 2
    assert found["rows"] >= 3
    assert seen["titles"] == ["Tested"] and not seen["open"]
    assert seen["db"].startswith(_own_prefix(studio)) and seen["db"] != left_over
    assert _rows(studio) == before and _tests_left(studio) == []


def test_a_damaged_media_file_is_found_and_repaired(studio) -> None:
    studio.run()
    sha = hashlib.sha256(b"clip one").hexdigest()
    place = studio.folder / backup_files.POOL / sha[:2] / sha
    place.write_bytes(b"CLIP ONE")  # the right size, so only the contents show it
    studio.later(days=8)
    assert "restore_test" in studio.run()
    error = studio.task("restore_test")["error"]
    assert "damaged (studio/a.mp4)" in error and _tests_left(studio) == []
    assert studio.actions()[-1] == "restore_test_failed"
    studio.later(days=1)
    studio.run()  # the backup copies the file again, and the test passes
    assert place.read_bytes() == b"clip one"
    assert studio.task("restore_test")["error"] is None


def test_what_is_wrong_with_a_backup_is_said(studio, monkeypatch) -> None:
    with pytest.raises(backup_files.BackupError, match="no backup"):
        restore_test.run(studio.settings)
    studio.film()
    log.record(None, "note_added")
    made = backup.create_backup(studio.settings)
    path = studio.folder / made["name"] / "manifest.json"
    whole = path.read_text()
    manifest = json.loads(whole)
    films = next(t for t in manifest["database"]["tables"] if t["table"] == "productions")
    films["rows"] += 1
    path.write_text(json.dumps(manifest))
    with pytest.raises(backup_files.BackupError, match="1 of 2 rows came back in productions"):
        restore_test.run(studio.settings)

    path.write_text(whole)
    (studio.folder / made["name"] / "database" / "productions.copy").write_bytes(b"")
    with pytest.raises(backup_files.BackupError, match=r"damaged \(database/productions.copy\)"):
        restore_test.run(studio.settings)

    studio.sql("ALTER TABLE studio_audit DISABLE TRIGGER ALL")
    studio.sql("UPDATE studio_audit SET actor = 'x' WHERE seq = 2")
    backup.create_backup(studio.settings)
    with pytest.raises(backup_files.BackupError, match=r"activity log .* entry 2 was changed"):
        restore_test.run(studio.settings)
    assert _tests_left(studio) == []


def test_only_test_databases_are_ever_dropped(studio) -> None:
    with psycopg.connect(studio.dsn, autocommit=True) as conn, conn.cursor() as cur:
        for name in (conn.info.dbname, "postgres", "studio_restore_test_x; DROP"):
            with pytest.raises(RuntimeError, match="not a test database"):
                restore_test._drop(cur, name)


def test_the_sample_stays_small() -> None:
    small = [{"bytes": 1}] * 200
    assert len(restore_test._sample(small)) == restore_test.SAMPLE_FILES
    huge = [{"bytes": 10**10}] * 5
    assert len(restore_test._sample(huge)) == 1 and restore_test._sample([]) == []


# ---------------------------------------------------------------------------
# Cleaning up finished films
# ---------------------------------------------------------------------------

NOW = datetime.now(UTC)
CLEANUP = "media_cleanup"


def test_finished_films_are_cleaned_exactly_as_shown(studio) -> None:
    old = studio.film("Long finished", delivered=NOW - timedelta(days=40))
    unused = [studio.take(old, "first cut"), studio.take(old, "second cut")]
    studio.take(old, "final cut")
    recent = studio.film("Just finished", delivered=NOW - timedelta(days=3))
    open_film = studio.film("Still open")
    for pid in (recent, open_film):
        studio.take(pid, "first cut")
        studio.take(pid, "final cut")

    shown = maintenance.cleanup_preview(studio.settings, 30)
    [film] = shown["films"]
    assert (film["title"], [f["asset_id"] for f in film["files"]]) == (
        "Long finished",
        sorted(unused),
    )
    assert shown["files"] == 2 and shown["bytes"] == film["bytes"] > 0
    assert {f["title"] for f in maintenance.cleanup_preview(studio.settings, 1)["films"]} == {
        "Long finished",
        "Just finished",
    }

    # Off until a person says so.
    before = dict(studio.media)
    assert CLEANUP not in studio.run() and studio.media == before
    assert maintenance.overview(studio.settings)["media_cleanup"] == {"enabled": False, "days": 30}
    upkeep.choose_cleanup(None, enabled=True, days=30, first_after=maintenance.DAILY)
    upkeep.choose_cleanup(None, enabled=True, days=30, first_after=maintenance.DAILY)
    entries = [e for e in log.list_entries(None)["entries"] if e["action"] == "media_cleanup_set"]
    assert [e["detail"] for e in entries] == [
        {"enabled": True, "days": 30, "before": {"enabled": False, "days": 30}}
    ]
    assert CLEANUP not in studio.run() and studio.media == before  # a day to think again

    studio.later(days=1)
    assert studio.run()[-1] == CLEANUP
    gone = {f"{old}/first cut", f"{old}/second cut"}
    assert set(before) - set(studio.media) == gone
    result = studio.task(CLEANUP)["result"]
    assert result == {"films": 1, "deleted": 2, "failed": 0, "bytes": film["bytes"]}
    [started] = [e for e in log.list_entries(None)["entries"] if e["action"] == "cleanup_started"]
    assert started["detail"]["automatic"] is True and started["actor"] == "the studio"
    assert maintenance.cleanup_preview(studio.settings, 30)["films"] == []


def test_a_clean_up_deletes_nothing_that_was_not_listed(studio, monkeypatch) -> None:
    old = studio.film(delivered=NOW - timedelta(days=40))
    studio.take(old, "first cut")
    studio.take(old, "second cut")
    real = media_cleanup.finished_films

    def then_another(*args, **kwargs):
        listed = real(*args, **kwargs)
        studio.take(old, "third cut")  # now the second one is unused as well
        return listed

    monkeypatch.setattr(media_cleanup, "finished_films", then_another)
    upkeep.choose_cleanup(None, enabled=True, days=30, first_after=timedelta(0))
    assert CLEANUP in studio.run()
    assert f"{old}/first cut" not in studio.media and f"{old}/second cut" in studio.media


def test_a_clean_up_says_what_stopped_it(studio, monkeypatch) -> None:
    old = studio.film(delivered=NOW - timedelta(days=40))
    for name in ("first cut", "final cut"):
        studio.take(old, name)
    upkeep.choose_cleanup(None, enabled=True, days=30, first_after=timedelta(0))
    monkeypatch.setenv("STUDIO_STORAGE_POLICY_JSON", "{oops")
    studio.run()
    assert "nothing was deleted" in studio.task(CLEANUP)["error"]
    assert maintenance.cleanup_preview(studio.settings, 30)["problems"]
    monkeypatch.delenv("STUDIO_STORAGE_POLICY_JSON")

    def locked(_settings, _key):
        raise RuntimeError("locked")

    monkeypatch.setattr(object_store, "delete_object", locked)
    studio.later(hours=1)
    studio.run()
    assert studio.task(CLEANUP)["error"] == "1 media files could not be deleted"
    with pytest.raises(ValueError, match="days must be"):
        upkeep.choose_cleanup(None, enabled=True, days=0, first_after=timedelta(0))


def test_a_restore_does_not_bring_old_choices_back(studio) -> None:
    upkeep.choose_cleanup(None, enabled=True, days=5, first_after=maintenance.DAILY)
    studio.run()
    [made] = backup.list_backups()
    upkeep.choose_cleanup(None, enabled=False, days=5, first_after=maintenance.DAILY)
    known = upkeep.load(None)
    backup.restore_backup(studio.settings, made["name"])
    assert upkeep.load(None) == known and known["backup"]["last_ok_at"]
    assert not upkeep.cleanup_choice(known)["enabled"]

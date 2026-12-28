"""Updating the database safely, and spending that outlives restores and deletions.

Every test has its own PostgreSQL database, built by the app's own migrations.
"""

from __future__ import annotations

import importlib
import os
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

from test_studio_productions import pg_dsn  # noqa: F401

backup = importlib.import_module("orchestrator.studio_backup")
database_setup = importlib.import_module("orchestrator.database_setup")
backup_files = importlib.import_module("orchestrator.backup_files")
core = importlib.import_module("orchestrator.storage_core")
migrations = importlib.import_module("orchestrator.migrations")
main = importlib.import_module("orchestrator.main")
readiness = importlib.import_module("orchestrator.readiness")
runtime = importlib.import_module("orchestrator.runtime")
sp = importlib.import_module("orchestrator.storage_productions")
spend = importlib.import_module("orchestrator.storage_spend")


@pytest.fixture
def studio(pg_dsn, tmp_path, monkeypatch):
    """An empty database, an empty backup folder and a copy of the migrations to change."""
    psycopg = importlib.import_module("psycopg")
    name = f"studio_update_{os.getpid()}"
    dsn = f"{pg_dsn} dbname={name}"
    with psycopg.connect(pg_dsn, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {name}")
    monkeypatch.setenv("STUDIO_BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.delenv(spend.MONTHLY_CAP_ENV, raising=False)
    scripts = tmp_path / "migrations"
    shutil.copytree(migrations._migration_dir(), scripts)
    settings = SimpleNamespace(
        migration_postgres_url=dsn,
        postgres_url=dsn,
        db_pool_min_size=1,
        db_pool_max_size=4,
        object_storage_enabled=False,
    )

    def query(sql, params=None):
        with psycopg.connect(dsn, autocommit=True) as conn:
            cur = conn.execute(sql, params)
            return cur.fetchall() if cur.description else []

    def migrate(up_to: int | None = None):
        folder = scripts
        if up_to is not None:
            folder = tmp_path / f"up-to-{up_to}"
            folder.mkdir()
            for path in scripts.glob("V*.sql"):
                if int(migrations._parse_version(path)) <= up_to:
                    shutil.copy(path, folder)
        migrations.apply_migrations(
            settings, migrations_dir=folder, copy_first=database_setup.copy_before_update
        )

    core.close_connection_pool()
    core.init_connection_pool(settings)
    yield SimpleNamespace(settings=settings, query=query, migrate=migrate, scripts=scripts)
    core.close_connection_pool()
    with psycopg.connect(pg_dsn, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


def _names() -> list[str]:
    return [item["name"] for item in backup.list_backups()]


def _production(title: str) -> str:
    return sp.create_production(None, title=title, tier="short", brief={})["production_id"]


def _reserve(pid: str | None, usd: float) -> str:
    return spend.reserve_text(None, pid, usd, purpose="writing")["reservation_id"]


def _spent(pid: str | None, usd: float) -> str:
    reservation = _reserve(pid, usd)
    assert spend.settle_text(None, reservation, usd)
    return reservation


def _month() -> tuple[float, float]:
    summary = spend.spend_summary(None)
    total = summary["settled_usd"] + summary["reserved_usd"]
    with core.get_connection() as conn, conn.cursor() as cur:
        assert spend._month_committed(cur, summary["period"]) == pytest.approx(total)
    return summary["settled_usd"], summary["reserved_usd"]


def _cost(pid: str) -> float:
    return sp.get_production(None, pid)["cost_actual_usd"]


def _links_hold(studio) -> bool:
    return not studio.query(
        "SELECT 1 FROM studio_spend_reservations r LEFT JOIN productions p USING (production_id) "
        "WHERE r.production_id IS NOT NULL AND p.production_id IS NULL"
    )


# ---------------------------------------------------------------------------
# Updating
# ---------------------------------------------------------------------------


def test_a_fresh_install_makes_no_backup(studio) -> None:
    studio.migrate()
    studio.migrate()
    assert _names() == []
    applied = studio.query("SELECT count(*) FROM schema_migrations")[0][0]
    assert applied == len(list(studio.scripts.glob("V*.sql")))


def test_a_failed_script_leaves_nothing_and_one_backup(studio) -> None:
    studio.migrate()
    pid = _production("Kept")
    bad = studio.scripts / "V900_bad.sql"
    good = "CREATE TABLE half_done (id INT); INSERT INTO half_done VALUES (1);"
    bad.write_text(f"{good} SELECT 1/0;")
    for _start in range(3):
        with pytest.raises(Exception, match="division by zero"):
            studio.migrate()
        assert studio.query("SELECT to_regclass('half_done')") == [(None,)]
        assert studio.query("SELECT 1 FROM schema_migrations WHERE version = '900'") == []
    (first,) = _names()
    assert first.startswith("studio-before-update-")
    # The lock is free again, or the next start would wait for ever.
    assert (
        studio.query(
            "SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND database = "
            "(SELECT oid FROM pg_database WHERE datname = current_database())"
        )
        == []
    )

    # The data changed since (the older version was used again): the old copy will not do.
    sp.update_production(None, pid, title="Renamed")
    bad.write_text(good)
    studio.migrate()
    assert studio.query("SELECT id FROM half_done") == [(1,)]
    assert len(_names()) == 2 and _names()[1] == first

    done = backup.restore_backup(studio.settings, first)
    assert done["media_added"] == 0 and not done["with_media"]
    assert sp.get_production(None, pid)["title"] == "Kept"


def test_a_version_row_that_cannot_be_written_undoes_the_script(studio) -> None:
    studio.migrate()
    (studio.scripts / "V900_x.sql").write_text(
        "CREATE TABLE half_done (id INT);"
        "ALTER TABLE schema_migrations ADD CONSTRAINT no_900 CHECK (version <> '900');"
    )
    with pytest.raises(Exception, match="no_900"):
        studio.migrate()
    assert studio.query("SELECT to_regclass('half_done')") == [(None,)]


def test_data_from_a_newer_version_is_refused(studio) -> None:
    studio.migrate()
    # A lower number this version does not know is no reason to lock anyone out.
    studio.query("INSERT INTO schema_migrations VALUES ('000', 'old', 'x')")
    studio.migrate()
    studio.query("INSERT INTO schema_migrations VALUES ('901', 'later', 'x')")
    (studio.scripts / "V900_x.sql").write_text("CREATE TABLE not_made (id INT);")
    with pytest.raises(migrations.MigrationRefused, match="newer version of theStudio"):
        studio.migrate()
    assert studio.query("SELECT to_regclass('not_made')") == [(None,)] and _names() == []


def test_no_update_without_a_copy(studio, tmp_path, monkeypatch) -> None:
    studio.migrate()
    (studio.scripts / "V900_x.sql").write_text("CREATE TABLE made (id INT);")
    blocked = tmp_path / "file"
    blocked.write_text("")
    monkeypatch.setenv("STUDIO_BACKUP_DIR", str(blocked / "inside"))
    with pytest.raises(migrations.MigrationRefused, match="can't write to the backup folder"):
        studio.migrate()
    assert studio.query("SELECT to_regclass('made')") == [(None,)]

    # No folder is set and none is mounted: there is nowhere to put a copy.
    monkeypatch.delenv("STUDIO_BACKUP_DIR")
    monkeypatch.setattr(backup, "DEFAULT_FOLDER", str(tmp_path / "not-mounted" / "backups"))
    studio.migrate()
    assert studio.query("SELECT to_regclass('made')") == [("made",)]


def test_the_reason_reaches_the_person(monkeypatch) -> None:
    import asyncio

    app = SimpleNamespace(state=SimpleNamespace(settings=None, redis=None, redis_ready=False))
    monkeypatch.setattr(runtime, "redis", None)
    monkeypatch.setattr(readiness, "initialize_app_state", lambda _app: None)
    for problem, shown in (
        (migrations.MigrationRefused("made by a newer version"), "made by a newer version"),
        (OSError("host=secret"), main.DATABASE_AWAY),
    ):

        def fail(_settings, problem=problem):
            raise problem

        monkeypatch.setattr(runtime.database_setup, "ensure_db_schema", fail)
        with pytest.raises(HTTPException) as caught:
            asyncio.run(readiness.ensure_db_ready(app))
        assert caught.value.status_code == 503 and caught.value.detail == shown


# ---------------------------------------------------------------------------
# Spending
# ---------------------------------------------------------------------------


def test_deleting_a_production_keeps_its_spending(studio) -> None:
    studio.migrate()
    pid = _production("First name")
    _spent(pid, 4)
    _reserve(pid, 1.5)
    _spent(None, 2)
    before = _month()
    assert before == (6, 1.5)
    sp.update_production(None, pid, title="Last name")
    studio.query("DELETE FROM productions WHERE production_id = %s", (pid,))
    assert _month() == before
    rows = studio.query(
        "SELECT DISTINCT production_id, production_ref, production_title "
        "FROM studio_spend_reservations WHERE production_ref IS NOT NULL"
    )
    assert rows == [(None, pid, "Last name")]


def test_a_restore_keeps_what_was_spent_since(studio) -> None:
    studio.migrate()
    pid = _production("Old")
    _spent(pid, 3)
    settled_later = _reserve(pid, 2)
    released_later = _reserve(pid, 7)
    still_open = _reserve(pid, 0.5)
    made = backup.create_backup(studio.settings)

    assert spend.settle_text(None, settled_later, 2.25)
    assert spend.release(None, released_later)
    _spent(pid, 10)
    later = _production("Later")
    _spent(later, 5)
    open_later = _reserve(later, 1)
    _spent(None, 0.75)
    month, cost = _month(), _cost(pid)
    assert month == (21, 1.5) and cost == 15.25

    saved = backup.restore_backup(studio.settings, made["name"])["saved_before"]
    assert _month() == month and _cost(pid) == cost and _links_hold(studio)
    assert sp.get_production(None, later) is None
    rows = studio.query(
        "SELECT DISTINCT production_id, production_title FROM studio_spend_reservations "
        "WHERE production_ref = %s",
        (later,),
    )
    assert rows == [(None, "Later")]
    # The same backup again adds nothing twice.
    backup.restore_backup(studio.settings, made["name"])
    assert _month() == month and _cost(pid) == cost

    # Work goes on, and closing a job whose production is gone still counts.
    _spent(pid, 1)
    assert spend.settle_text(None, open_later, 1)
    assert spend.settle_text(None, still_open, 0.5)
    assert _month() == (23.5, 0)

    # Going back to the state before the restore brings the later production back, linked
    # to all its spending.
    backup.restore_backup(studio.settings, saved)
    assert _month() == (23.5, 0) and _links_hold(studio)
    assert _cost(later) == 6 and _cost(pid) == 16.75
    assert studio.query(
        "SELECT count(*) FROM studio_spend_reservations WHERE production_id = %s", (later,)
    ) == [(2,)]

    # The rules the restore switched off are on again.
    studio.query("DELETE FROM productions WHERE production_id = %s", (later,))
    assert _links_hold(studio) and _month() == (23.5, 0)
    with pytest.raises(Exception, match="foreign key"):
        studio.query(
            "INSERT INTO studio_spend_reservations (reservation_id, production_id, amount_usd, "
            "period) VALUES ('x', 'nobody', 1, '2026-12')"
        )


def test_a_closed_row_never_counts_for_less(studio) -> None:
    studio.migrate()
    pid = _production("P")
    more, less, reopened = _spent(pid, 2), _spent(pid, 2), _spent(pid, 2)
    made = backup.create_backup(studio.settings)
    sql = "UPDATE studio_spend_reservations SET actual_usd = %s, status = %s "
    sql += "WHERE reservation_id = %s"
    studio.query(sql, (5, "settled", more))
    studio.query(sql, (0, "released", less))
    studio.query(sql, (None, "reserved", reopened))
    backup.restore_backup(studio.settings, made["name"])
    assert _month() == (9, 0) and _cost(pid) == 9


def test_a_backup_from_before_v020_restores(studio) -> None:
    studio.migrate(up_to=19)
    pid = _production("From before")
    waiting = "rsv-waiting"
    # As the older version wrote them, without the columns that came later.
    old = "INSERT INTO studio_spend_reservations (reservation_id, production_id, amount_usd, "
    old += "actual_usd, status, period) VALUES (%s, %s, %s, %s, %s, %s)"
    month = spend.current_period()
    with core.get_connection() as conn:
        conn.execute(old, ("rsv-spent", pid, 3, 3, "settled", month))
        conn.execute(old, (waiting, pid, 1, None, "reserved", month))
        conn.execute("UPDATE productions SET cost_actual_usd = 3")

    studio.migrate()
    (made,) = _names()
    named = "SELECT DISTINCT production_id, production_ref, production_title "
    named += "FROM studio_spend_reservations"
    assert studio.query(named) == [(pid, pid, "From before")]

    assert spend.settle_text(None, waiting, 1)
    _spent(pid, 4)
    backup.restore_backup(studio.settings, made)
    assert _month() == (8, 0) and _cost(pid) == 8 and _links_hold(studio)
    assert studio.query(named) == [(pid, pid, "From before")]


def test_no_restore_into_data_that_is_not_updated(studio) -> None:
    studio.migrate(up_to=19)
    made = backup.create_backup(studio.settings)
    with pytest.raises(backup_files.BackupError, match="not finished updating"):
        backup.restore_backup(studio.settings, made["name"])

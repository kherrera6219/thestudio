"""The studio's limited database account: what it can do, and what it cannot do any way.

Real PostgreSQL, the real migrations and an installed database from an older version. The
studio's own tests, also the one from idea to finished film, run as this account as well
(the ``db`` fixture in ``test_studio_productions.py``).
"""

from __future__ import annotations

import importlib
import logging
import os
import shutil
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

from test_studio_productions import MIGRATION_DIR, _make, pg_dsn  # noqa: F401

core = importlib.import_module("orchestrator.storage_core")
database_setup = importlib.import_module("orchestrator.database_setup")
access = importlib.import_module("orchestrator.database_access")
migrations = importlib.import_module("orchestrator.migrations")
backup = importlib.import_module("orchestrator.studio_backup")
agents = importlib.import_module("orchestrator.storage_agents")
spend = importlib.import_module("orchestrator.storage_spend")
sp = importlib.import_module("orchestrator.storage_productions")
log = importlib.import_module("orchestrator.storage_audit")
jobs = importlib.import_module("orchestrator.storage_jobs")

EVENT = """
INSERT INTO agent_action_events (event_id, project_id, mission_id, agent_id, service_name,
    event_type, started_at, event_digest_sha256, created_at)
VALUES (%s, 'p', 'm1', 'a', 's', 't', now(), 'd', now() - interval '200 days')
"""


@pytest.fixture(scope="module")
def studio(pg_dsn, tmp_path_factory):
    """A database as version 19 left it, with data, opened by this version."""
    psycopg = pytest.importorskip("psycopg")
    tag = f"studio_acc_{os.getpid()}_{uuid.uuid4().hex[:6]}"
    old_user, app = f"{tag}_old", f"{tag}_app"
    server = pg_dsn.rsplit(" dbname=", 1)[0]
    before = tmp_path_factory.mktemp("before")
    for path in MIGRATION_DIR.glob("V*.sql"):
        if int(path.name[1:4]) <= 19:
            shutil.copy(path, before)
    folder = tmp_path_factory.mktemp("backups")
    env = pytest.MonkeyPatch()
    env.setenv("STUDIO_BACKUP_DIR", str(folder))
    with psycopg.connect(pg_dsn, autocommit=True) as admin:
        # As in an installation: the user of the old database is its owner and a superuser.
        admin.execute(f"CREATE ROLE {old_user} LOGIN SUPERUSER")
        admin.execute(f"CREATE DATABASE {tag} OWNER {old_user}")
    owner_dsn = f"{server} dbname={tag} user={old_user}"
    settings = SimpleNamespace(
        postgres_url=f"{server} dbname={tag} user={app} password=for-tests-only",
        migration_postgres_url=owner_dsn,
        db_pool_min_size=1,
        db_pool_max_size=5,
        audit_retention_days=90,
        object_storage_enabled=False,
    )
    try:
        migrations.apply_migrations(settings, connect=core.db_connect, migrations_dir=before)
        with psycopg.connect(owner_dsn) as conn:
            conn.execute("INSERT INTO productions (production_id, title) VALUES ('old', 'Old')")
            conn.execute(
                "INSERT INTO studio_spend_reservations (reservation_id, production_id, "
                "amount_usd, period) VALUES ('r-old', 'old', 3, '2026-12')"
            )
            conn.execute(
                "INSERT INTO missions (mission_id, prompt, state, created_at) "
                "VALUES ('m1', 'x', 'QUEUED', now())"
            )
            conn.execute(EVENT, ("e1",))
        database_setup.ensure_db_schema(settings)
        core.close_connection_pool()
        core.init_connection_pool(settings)
        yield SimpleNamespace(
            settings=settings, owner=owner_dsn, app=app, name=tag, server=server, folder=folder
        )
    finally:
        core.close_connection_pool()
        env.undo()
        with psycopg.connect(pg_dsn, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {tag} WITH (FORCE)")
            for role in (app, old_user):
                admin.execute(f"DROP ROLE IF EXISTS {role}")


@pytest.fixture
def refused(studio):
    """Assert that the studio's account may not run a statement."""
    import psycopg

    def check(statement: str) -> None:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with core.get_connection() as conn:
                conn.execute(statement)

    return check


def _ask(dsn: str, statement: str) -> list:
    import psycopg

    with psycopg.connect(dsn, autocommit=True) as conn:
        return conn.execute(statement).fetchall()


def test_an_old_installation_opens_with_its_data_under_the_new_account(studio) -> None:
    with core.get_connection() as conn:
        assert conn.execute("SELECT current_user").fetchone() == (studio.app,)
    assert sp.get_production(None, "old")["title"] == "Old"
    assert core.get_database_diagnostics(studio.settings)["table_counts"]["productions"] >= 1
    newest = _ask(studio.owner, "SELECT max(version) FROM schema_migrations")[0][0]
    assert core.get_database_diagnostics(studio.settings)["latest_migration_version"] == newest
    # The old data was saved before the update, as always.
    assert any("before-update" in item["name"] for item in backup.list_backups())


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE agent_action_events SET status = 'x'",
        "DELETE FROM agent_action_events",
        "TRUNCATE agent_action_events",
        "INSERT INTO agent_action_events SELECT * FROM agent_action_events "
        "ON CONFLICT (event_id) DO UPDATE SET status = 'x'",
        "DELETE FROM missions",  # would take the audit rows along
        "TRUNCATE missions CASCADE",
        "UPDATE llm_usage_events SET created_at = now()",
        "DELETE FROM mission_audit_reports",
        "SELECT * FROM prune_audit_tables(0)",
        "DELETE FROM studio_spend_reservations",
        "TRUNCATE studio_spend_reservations",
        "UPDATE studio_spend_reservations SET amount_usd = 0",
        "UPDATE studio_spend_reservations SET period = '1999-01'",
        "DELETE FROM schema_migrations",
        "INSERT INTO schema_migrations VALUES ('999', 'x', 'x')",
    ],
)
def test_the_record_cannot_be_changed(refused, statement) -> None:
    refused(statement)


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE TABLE mine (id int)",
        "CREATE TEMP TABLE mine (id int)",
        "CREATE SCHEMA mine",
        "CREATE FUNCTION mine() RETURNS int LANGUAGE sql AS 'SELECT 1'",
        "ALTER TABLE productions ADD COLUMN mine int",
        "DROP TABLE productions",
        "ALTER TABLE agent_action_events DISABLE TRIGGER ALL",
        "CREATE TRIGGER t BEFORE INSERT ON productions FOR EACH ROW "
        "EXECUTE FUNCTION studio_spend_keep_title()",
        "CREATE OR REPLACE FUNCTION studio_spend_keep_title() RETURNS trigger "
        "LANGUAGE plpgsql AS 'BEGIN RETURN NULL; END'",
        "SET session_replication_role = replica",
        "CREATE ROLE mine SUPERUSER",
        "COPY productions TO PROGRAM 'cat'",
        "SELECT pg_read_file('/etc/hostname')",
        "SELECT setval('studio_jobs_token_seq', 1)",
    ],
)
def test_the_schema_cannot_be_changed_and_there_is_no_way_up(refused, statement) -> None:
    refused(statement)


def test_the_account_cannot_become_the_owner(studio, refused) -> None:
    owner = studio.owner.rsplit("user=", 1)[1]
    refused(f"SET ROLE {owner}")
    refused(f"GRANT {owner} TO {studio.app}")
    refused(f"ALTER ROLE {studio.app} SUPERUSER")
    # Given by hand, or left by someone who got further once: gone at the next start.
    for given in (
        f"GRANT {owner} TO {studio.app}",
        f"ALTER ROLE {studio.app} CREATEROLE BYPASSRLS",
        f"GRANT ALL ON agent_action_events TO {studio.app}",
        "GRANT DELETE ON llm_usage_events TO PUBLIC",
        f"ALTER TABLE productions OWNER TO {studio.app}",
    ):
        _run(studio.owner, given)
    database_setup.ensure_db_schema(studio.settings)
    core.renew_connection_pool(studio.settings)
    for statement in (
        f"SET ROLE {owner}",
        "CREATE ROLE mine",
        "DELETE FROM agent_action_events",
        "DELETE FROM llm_usage_events",
        "DROP TABLE productions",
    ):
        refused(statement)


def _run(dsn: str, statement: str) -> None:
    import psycopg

    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(statement)


def test_functions_of_the_owner_find_only_the_studios_own_tables(studio) -> None:
    rows = _ask(studio.owner, "SELECT proname, proconfig FROM pg_proc WHERE prosecdef AND "
                "pronamespace = 'public'::regnamespace")  # fmt: skip
    assert ("prune_audit_tables", ["search_path=public, pg_temp"]) in rows


def test_tables_of_later_versions_are_covered(studio, refused, monkeypatch) -> None:
    monkeypatch.setattr(access, "APPEND_ONLY", (*access.APPEND_ONLY, "zz_audit"))
    for table in ("zz_audit", "zz_later"):
        _run(studio.owner, f"CREATE TABLE {table} (id bigserial PRIMARY KEY, note text)")
    # Usable at once, and complete after the next start.
    with core.get_connection() as conn:
        conn.execute("INSERT INTO zz_later (note) VALUES ('a')")
    database_setup.ensure_db_schema(studio.settings)
    with core.get_connection() as conn:
        conn.execute("UPDATE zz_later SET note = 'b'")
        conn.execute("DELETE FROM zz_later")
        conn.execute("INSERT INTO zz_audit (note) VALUES ('what happened')")
        assert conn.execute("SELECT note FROM zz_audit").fetchall() == [("what happened",)]
    for statement in ("UPDATE zz_audit SET note = ''", "DELETE FROM zz_audit",
                      "TRUNCATE zz_audit", "DROP TABLE zz_audit"):  # fmt: skip
        refused(statement)


def test_the_activity_log_can_only_grow(studio, refused) -> None:
    log.record(None, "note_added", detail={"number": 1})
    assert log.verify(None)["state"] == "verified"
    # The rights refuse it, before any trigger is asked.
    for statement in ("UPDATE studio_audit SET actor = 'x'", "DELETE FROM studio_audit",
                      "TRUNCATE studio_audit", "DROP TABLE studio_audit",
                      "ALTER TABLE studio_audit DISABLE TRIGGER ALL",
                      "DELETE FROM studio_audit_head", "TRUNCATE studio_audit_head"):  # fmt: skip
        refused(statement)


def test_spend_jobs_and_deleting_a_production_work(studio) -> None:
    pid = _make(None, title="Spends")["production_id"]
    _run(
        studio.owner,
        f"UPDATE productions SET cost_cap_usd = 10, status = 'in_production' WHERE production_id = '{pid}'",
    )
    held = spend.reserve(None, pid, 2.0, purpose="shot")["reservation_id"]
    assert spend.mark_submitted(None, held, "sample")
    with core.get_connection() as conn, conn.cursor() as cur:
        spend.settle_in_transaction(cur, pid, held, 1.5)
    job = jobs.claim(None, pid, "shoot", owner="here")
    jobs.finish(None, job, "finished")
    with core.get_connection() as conn:
        # Its spending stays, with the name it had (a trigger with this account's rights).
        conn.execute("DELETE FROM productions WHERE production_id = %s", (pid,))
    row = _ask(studio.owner, "SELECT production_id, production_title, actual_usd FROM "
               f"studio_spend_reservations WHERE reservation_id = '{held}'")[0]  # fmt: skip
    assert (row[0], row[1], float(row[2])) == (None, "Spends", 1.5)


def test_old_audit_rows_go_only_through_retention(studio) -> None:
    _run(studio.owner, "INSERT INTO agent_action_events SELECT 'e2', project_id, mission_id, "
         "agent_id, service_name, event_type, status, object_type, object_id, tool_name, trace_id,"
         " span_id, correlation_id, parent_event_id, started_at, ended_at, duration_ms, "
         "payload_summary_json, content_sha256, blob_ref, prev_event_digest_sha256, "
         "event_digest_sha256, now() FROM agent_action_events WHERE event_id = 'e1'")  # fmt: skip
    done = {
        row["table_name"]: row["rows_deleted"] for row in agents.prune_audit_tables(studio.settings)
    }
    assert done["agent_action_events"] == 1
    assert _ask(studio.owner, "SELECT event_id FROM agent_action_events") == [("e2",)]


def test_a_backup_and_a_restore_work_and_leave_the_rights_alone(studio, refused) -> None:
    kept = _make(None, title="Before the backup")["production_id"]
    made = backup.create_backup(studio.settings)
    sp.update_production(None, kept, title="After")
    backup.restore_backup(studio.settings, made["name"])
    assert sp.get_production(None, kept)["title"] == "Before the backup"
    _make(None, title="After the restore")
    refused("DELETE FROM agent_action_events")
    refused("CREATE TABLE mine (id int)")


def test_a_start_that_breaks_off_changes_no_rights(studio, monkeypatch) -> None:
    def broken(*_args):
        raise RuntimeError("the PC was switched off")

    monkeypatch.setattr(access, "_check", broken)
    with pytest.raises(RuntimeError, match="switched off"):
        database_setup.ensure_db_schema(studio.settings)
    assert sp.get_production(None, "old")
    monkeypatch.undo()
    database_setup.ensure_db_schema(studio.settings)


def test_the_owners_password_for_both_accounts_is_warned_about(studio, caplog) -> None:
    same = SimpleNamespace(
        **{
            **vars(studio.settings),
            "migration_postgres_url": f"{studio.owner} password=for-tests-only",
        }
    )
    with caplog.at_level(logging.WARNING):
        assert access.apply(same, connect=core.db_connect)
    assert "POSTGRES_APP_PASSWORD" in caplog.text and "for-tests-only" not in caplog.text


def test_an_owner_who_may_not_make_accounts_is_told_so(studio) -> None:
    plain = f"{studio.name}_plain"
    _run(studio.owner, f"CREATE ROLE {plain} LOGIN")
    settings = SimpleNamespace(
        postgres_url=f"{studio.server} dbname={studio.name} user={studio.name}_none",
        migration_postgres_url=f"{studio.server} dbname={studio.name} user={plain}",
    )
    try:
        with pytest.raises(migrations.MigrationRefused, match="MIGRATION_POSTGRES_URL"):
            access.apply(settings, connect=core.db_connect)
    finally:
        _run(studio.owner, f"DROP ROLE {plain}")


@pytest.mark.parametrize("owner_url", ["", "postgresql://u:p@postgres:5432/ulr?sslmode=require"])
def test_one_account_for_everything_still_works_with_a_warning(
    caplog, monkeypatch, owner_url
) -> None:
    app_url = "postgresql://u:p@pgbouncer:5432/ulr"
    settings = SimpleNamespace(postgres_url=app_url, migration_postgres_url=owner_url or app_url)

    def never(_settings):
        raise AssertionError("there is nothing to set up")

    monkeypatch.setattr(access, "_warned", False)
    with caplog.at_level(logging.WARNING):
        assert not access.apply(settings, connect=never)
        assert not access.apply(settings, connect=never)
    assert [r.message for r in caplog.records if "owner's account" in r.message] != []
    assert len(caplog.records) == 1
    assert ":p@" not in caplog.text

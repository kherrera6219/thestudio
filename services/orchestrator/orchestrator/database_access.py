"""database_access.py: the running studio works in the database as a limited account.

Two addresses, two accounts. The owner (``MIGRATION_POSTGRES_URL``) changes the schema,
backs up, restores and prunes old audit rows. Everything else uses the account in
``POSTGRES_URL``, which reads and writes rows and nothing more: no DDL, no TRUNCATE, no
changing or deleting of audit rows, no deleting of spend. So a flaw in a query cannot
rewrite the history of what the studio did.

``apply`` runs as the owner after the migrations on every start. It makes the account when
it is missing (an installed database from an older version has none), gives it the password
from ``POSTGRES_URL`` and sets every table's rights anew, so tables made by later migrations
need nothing here unless their rows must not change. With one address for both, as in a
simple developer setup, there is no second account and ``apply`` only says so.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, Final

from .migrations import MIGRATION_ADVISORY_LOCK_ID, MigrationRefused
from .settings import Settings

try:
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import conninfo_to_dict
except ModuleNotFoundError:
    psycopg = None  # type: ignore[assignment]

LOGGER = logging.getLogger(__name__)

# Rows are added and never changed. A new audit table belongs in this list.
APPEND_ONLY: Final[tuple[str, ...]] = (
    "agent_action_events",
    "agent_runtime_events",
    "llm_usage_events",
    "mission_audit_reports",
    "mission_state_events",
    "studio_audit",
)
# Rows that change and never go away: the sealed end of the activity log, and what is left of
# deleted productions (a restored backup must not bring those back).
KEPT_ROWS: Final[tuple[str, ...]] = ("studio_audit_head", "studio_deleted_productions")
# Only the owner writes these.
READ_ONLY: Final[tuple[str, ...]] = ("schema_migrations",)
# Money: rows stay, and what was reserved, when and for whom stays as it was written.
SPEND_LEDGER: Final[str] = "studio_spend_reservations"
SPEND_FIXED_COLUMNS: Final[tuple[str, ...]] = (
    "reservation_id",
    "production_id",
    "production_ref",
    "amount_usd",
    "period",
    "created_at",
    "job_id",
    "submission_tracked",
)
# Any one of these would let the account change or hide what an audit table says.
_FORBIDDEN_ON_AUDIT: Final[str] = "UPDATE, DELETE, TRUNCATE, TRIGGER"

_warned = False


def _user(url: str) -> str:
    return str(conninfo_to_dict(url).get("user") or "")


def is_limited(settings: Any) -> bool:
    """Whether the running studio has an account of its own, apart from the owner's."""
    app_url = str(getattr(settings, "postgres_url", "") or "")
    owner_url = str(getattr(settings, "migration_postgres_url", "") or "")
    if psycopg is None or not app_url or not owner_url or app_url == owner_url:
        return False
    return _user(app_url) not in ("", _user(owner_url))


def apply(settings: Settings, *, connect: Callable[[Settings], Any]) -> bool:
    """Make the studio's account and set its rights. False when it has no account of its own."""
    global _warned
    if not is_limited(settings):
        if not _warned:
            _warned = True
            LOGGER.warning(
                "the studio uses the database owner's account for everything, so the database "
                "does not protect the audit tables from it. Give POSTGRES_URL an account of its "
                "own and MIGRATION_POSTGRES_URL the owner's (docs/STORAGE_LAYER.md)"
            )
        return False
    app = conninfo_to_dict(settings.postgres_url)
    name, password = str(app["user"]), str(app.get("password") or "")
    if password and password == conninfo_to_dict(settings.migration_postgres_url).get("password"):
        LOGGER.warning(
            "the studio's database account has the owner's password; give it one of its own "
            "(POSTGRES_APP_PASSWORD)"
        )
    try:
        with connect(settings) as conn, conn.cursor() as cur:
            # The migrations' lock: two processes that start together take turns.
            cur.execute("SELECT pg_advisory_lock(%s)", (MIGRATION_ADVISORY_LOCK_ID,))
            try:
                # All or nothing: a running studio never sees the rights half set.
                with conn.transaction():
                    _make_account(conn, cur, name, password)
                    _close_ways_up(cur, name)
                    _grant(cur, name)
                    _check(cur, name)
            finally:
                cur.execute("SELECT pg_advisory_unlock(%s)", (MIGRATION_ADVISORY_LOCK_ID,))
    except psycopg.errors.InsufficientPrivilege as exc:
        raise MigrationRefused(
            "theStudio could not set up its limited database account, because the account in "
            "MIGRATION_POSTGRES_URL may not do that. Use the owner of the database there"
        ) from exc
    return True


def _run(cur: Any, statement: str, **names: Any) -> None:
    cur.execute(sql.SQL(statement).format(**names))


def _make_account(conn: Any, cur: Any, name: str, password: str) -> None:
    app = sql.Identifier(name)
    cur.execute(
        """
        SELECT rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls
        FROM pg_roles WHERE rolname = %s
        """,
        (name,),
    )
    row = cur.fetchone()
    if row is None:
        _run(cur, "CREATE ROLE {app} LOGIN", app=app)
    elif row[0]:
        _run(
            cur,
            "ALTER ROLE {app} NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS",
            app=app,
        )
    # An account may change its own settings and password: put both back.
    _run(cur, "ALTER ROLE {app} LOGIN", app=app)
    _run(cur, "ALTER ROLE {app} RESET ALL", app=app)
    cur.execute("SELECT current_database()")
    here = sql.Identifier(cur.fetchone()[0])
    _run(cur, "ALTER ROLE {app} IN DATABASE {here} RESET ALL", app=app, here=here)
    if password:
        # Only the hash leaves this process, so no server log can hold the password.
        hashed = conn.pgconn.encrypt_password(password.encode(), name.encode(), b"scram-sha-256")
        _run(cur, "ALTER ROLE {app} PASSWORD {hash}", app=app, hash=sql.Literal(hashed.decode()))


def _close_ways_up(cur: Any, name: str) -> None:
    """Take away what would let the account act as another one, or own anything."""
    app = sql.Identifier(name)
    cur.execute(
        """
        SELECT m.roleid::regrole::text, m.grantor::regrole::text
        FROM pg_auth_members m WHERE m.member = %s::regrole
        """,
        (app.as_string(cur),),
    )
    for role, grantor in cur.fetchall():
        # Both names come quoted from regrole.
        _run(
            cur,
            "REVOKE {role} FROM {app} GRANTED BY {grantor} CASCADE",
            role=sql.SQL(role),
            app=app,
            grantor=sql.SQL(grantor),
        )
    cur.execute(
        """
        SELECT EXISTS (
            SELECT 1 FROM pg_shdepend
            WHERE refclassid = 'pg_authid'::regclass AND refobjid = %s::regrole
              AND deptype = 'o'
              AND dbid IN (0, (SELECT oid FROM pg_database WHERE datname = current_database()))
        )
        """,
        (app.as_string(cur),),
    )
    if cur.fetchone()[0]:
        # The owner of a table can do anything to it, whatever its rights say.
        _run(cur, "REASSIGN OWNED BY {app} TO CURRENT_USER", app=app)


def _grant(cur: Any, name: str) -> None:
    app = sql.Identifier(name)
    cur.execute("SELECT current_database(), current_schema()")
    database, schema_name = cur.fetchone()
    schema = sql.Identifier(schema_name)
    where = {"app": app, "db": sql.Identifier(database), "schema": schema}
    # TEMPORARY too: with a temporary table, a caller can put its own in the way of a
    # function that runs with the owner's rights.
    _run(cur, "REVOKE CREATE, TEMPORARY ON DATABASE {db} FROM PUBLIC, {app}", **where)
    _run(cur, "GRANT CONNECT ON DATABASE {db} TO {app}", **where)
    _run(cur, "REVOKE CREATE ON SCHEMA {schema} FROM PUBLIC, {app}", **where)
    _run(cur, "GRANT USAGE ON SCHEMA {schema} TO {app}", **where)
    # A table made later can be used at once; the rest of its rights come with the next start.
    _run(
        cur,
        "ALTER DEFAULT PRIVILEGES IN SCHEMA {schema} GRANT SELECT, INSERT ON TABLES TO {app}",
        **where,
    )
    _run(
        cur,
        "ALTER DEFAULT PRIVILEGES IN SCHEMA {schema} GRANT USAGE, SELECT ON SEQUENCES TO {app}",
        **where,
    )
    _run(cur, "REVOKE ALL ON ALL TABLES IN SCHEMA {schema} FROM PUBLIC, {app}", **where)
    _run(cur, "REVOKE ALL ON ALL SEQUENCES IN SCHEMA {schema} FROM PUBLIC, {app}", **where)
    _run(cur, "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {schema} TO {app}", **where)
    kept = _parents_of_audit_rows(cur, schema_name)
    cur.execute(
        """
        SELECT c.relname, c.relkind IN ('r', 'p') FROM pg_class c
        WHERE c.relnamespace = %s::regnamespace AND c.relkind IN ('r', 'p', 'v', 'm')
        ORDER BY c.relname
        """,
        (schema.as_string(cur),),
    )
    for table, holds_rows in cur.fetchall():
        rights = "SELECT, INSERT, UPDATE, DELETE"
        if table in READ_ONLY or not holds_rows:
            rights = "SELECT"
        elif table in APPEND_ONLY:
            rights = "SELECT, INSERT"
        elif table == SPEND_LEDGER:
            rights = f"SELECT, INSERT, UPDATE ({_changing_columns(cur, schema_name)})"
        elif table in kept or table in KEPT_ROWS:
            rights = "SELECT, INSERT, UPDATE"
        _run(
            cur,
            "GRANT {rights} ON {schema}.{table} TO {app}",
            rights=sql.SQL(rights),
            table=sql.Identifier(table),
            **where,
        )
    _limit_functions(cur, name, schema_name)


def _changing_columns(cur: Any, schema: str) -> str:
    cur.execute(
        """
        SELECT string_agg(quote_ident(column_name), ', ') FROM information_schema.columns
        WHERE table_schema = %s AND table_name = %s AND column_name <> ALL(%s)
        """,
        (schema, SPEND_LEDGER, list(SPEND_FIXED_COLUMNS)),
    )
    return str(cur.fetchone()[0])


def _parents_of_audit_rows(cur: Any, schema: str) -> set[str]:
    """Tables whose deleted rows would take audit rows along (ON DELETE CASCADE)."""
    cur.execute(
        """
        WITH RECURSIVE kept AS (
            SELECT c.oid FROM pg_class c
            WHERE c.relnamespace = %s::regnamespace AND c.relname = ANY(%s)
            UNION
            SELECT f.confrelid FROM pg_constraint f JOIN kept ON f.conrelid = kept.oid
            WHERE f.contype = 'f' AND f.confdeltype = 'c'
        )
        SELECT c.relname FROM kept JOIN pg_class c USING (oid)
        """,
        (sql.Identifier(schema).as_string(cur), list(APPEND_ONLY)),
    )
    return {str(row[0]) for row in cur.fetchall()}


def _limit_functions(cur: Any, name: str, schema: str) -> None:
    """Functions with the owner's rights are the owner's to call (``prune_audit_tables``)."""
    cur.execute(
        """
        SELECT p.oid::regprocedure::text,
               NOT EXISTS (
                   SELECT 1 FROM unnest(p.proconfig) setting WHERE setting LIKE 'search_path=%%'
               )
        FROM pg_proc p
        WHERE p.pronamespace = %s::regnamespace AND p.prosecdef
          AND NOT EXISTS (
              SELECT 1 FROM pg_depend d
              WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e'
          )
        """,
        (sql.Identifier(schema).as_string(cur),),
    )
    for function, open_path in cur.fetchall():
        names = {"function": sql.SQL(function), "app": sql.Identifier(name)}
        _run(cur, "REVOKE ALL ON FUNCTION {function} FROM PUBLIC, {app}", **names)
        if open_path:
            # Without a fixed path, the caller decides which tables the function finds.
            _run(
                cur,
                "ALTER FUNCTION {function} SET search_path = {schema}, pg_temp",
                schema=sql.Identifier(schema),
                **names,
            )


def _check(cur: Any, name: str) -> None:
    """Refuse to start with an account that has more than it should, from whatever source."""
    cur.execute(
        """
        SELECT r.rolname FROM pg_roles r
        WHERE r.rolname <> %(app)s AND pg_has_role(%(app)s, r.oid, 'MEMBER')
        UNION ALL
        SELECT c.relname FROM pg_class c
        WHERE c.relnamespace = current_schema()::regnamespace AND c.relkind IN ('r', 'p')
          AND c.relname = ANY(%(audit)s)
          AND has_table_privilege(%(app)s, c.oid, %(forbidden)s)
        """,
        {"app": name, "audit": list(APPEND_ONLY), "forbidden": _FORBIDDEN_ON_AUDIT},
    )
    too_much = [str(row[0]) for row in cur.fetchall()]
    if too_much:
        raise MigrationRefused(
            f"the studio's database account {name} still has rights it must not have, through "
            f"{', '.join(too_much)}. Take them away as an administrator of the database"
        )

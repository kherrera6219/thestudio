"""storage_core.py — Shared DB infrastructure for the orchestrator storage layer.

Provides the psycopg import shim, connection factory, schema migration helper,
and the low-level JSON/datetime helpers used by every domain storage module.

Do not import domain storage modules from here (would create circular imports).
"""

from __future__ import annotations

import json
import logging
import selectors
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, Final, cast

try:
    import psycopg
except ModuleNotFoundError:
    psycopg = None  # type: ignore[assignment]

try:
    from psycopg_pool import ConnectionPool
except ModuleNotFoundError:
    ConnectionPool = None  # type: ignore[assignment,misc]

from . import database_access, migrations
from .settings import Settings

logger = logging.getLogger(__name__)

_pool: ConnectionPool | None = None

# How long a request waits for a connection before the caller is told to try again.
POOL_WAIT_SECONDS: Final[float] = 5.0
# How long a connection may take to answer "SELECT 1". One that takes longer is dropped.
ANSWER_SECONDS: Final[float] = 2.0
# The pool's pauses between attempts to connect double each time and start over after this
# long. Its own default of five minutes leaves it asleep long after the database is back.
RECONNECT_SECONDS: Final[float] = 5.0
# A server that vanished without closing its connections is noticed within about 20 s.
CONNECT_OPTIONS: Final[dict[str, int]] = {
    "connect_timeout": 3,
    "keepalives": 1,
    "keepalives_idle": 10,
    "keepalives_interval": 3,
    "keepalives_count": 3,
}

# What a storage call raises when the database, or the pool in front of it, fails it.
DatabaseFailure: type[Exception] = ConnectionError if psycopg is None else psycopg.OperationalError
# Text PostgreSQL refuses to keep: a zero byte, or half of a surrogate pair.
UnstorableText: type[Exception] = ValueError if psycopg is None else psycopg.DataError
# SQLSTATE classes and codes that pass: connection trouble, a lost race between two
# transactions, a server that is stopping or starting, and too many connections.
_PASSING_STATES: Final[tuple[str, ...]] = ("08", "40", "57P", "53300")


def is_unstorable_text(exc: Exception) -> bool:
    """Whether the caller's text has a character that can't be saved, and nothing else is wrong."""
    if isinstance(exc, UnicodeEncodeError):
        return True
    return getattr(exc, "sqlstate", None) == "22P05" or "cannot contain NUL" in str(exc)


def is_passing_failure(exc: Exception) -> bool:
    """Whether trying again shortly can help. A full disk or a cancelled query is not that."""
    state = getattr(exc, "sqlstate", None)
    return state is None or str(state).startswith(_PASSING_STATES)


def check_answers(conn: Any, timeout: float = ANSWER_SECONDS) -> None:
    """Ask an idle connection ``SELECT 1`` and raise, with it closed, unless it answers in time.

    The pool runs this on every connection it hands out. Its own ``check_connection`` has no
    time limit, and PgBouncer keeps a question waiting while the database behind it is away.
    """
    deadline = time.monotonic() + timeout
    pgconn = conn.pgconn
    try:
        pgconn.send_query(b"SELECT 1")
        with selectors.DefaultSelector() as selector:
            selector.register(pgconn.socket, selectors.EVENT_READ)
            while True:
                while pgconn.is_busy():
                    if not selector.select(max(0.0, deadline - time.monotonic())):
                        raise DatabaseFailure(f"the database did not answer within {timeout:g} s")
                    pgconn.consume_input()
                result = pgconn.get_result()
                if result is None:
                    return
                if result.error_message:
                    raise DatabaseFailure(result.error_message.decode(errors="replace").strip())
    except BaseException:
        conn.close()
        raise


def open_connection(url: str) -> Any:
    """Open a single connection, outside the pool."""
    if psycopg is None:
        raise RuntimeError("psycopg dependency is not installed")
    # prepare_threshold=None disables psycopg's automatic server-side prepared
    # statements, kept for parity with the pooled path.
    options = cast("dict[str, Any]", CONNECT_OPTIONS)
    return psycopg.connect(url, autocommit=True, prepare_threshold=None, **options)


def db_connect(settings: Settings) -> Any:
    """Open a single, direct connection (no pool) as the database's owner.

    Used for backups, restores, audit retention and schema migrations. The last take a
    session-level advisory lock and so require a stable session. Connects via
    ``migration_postgres_url`` (Postgres directly) rather than ``postgres_url`` (PgBouncer):
    in transaction-pool mode the bouncer reassigns the backend and runs DISCARD ALL between
    statements, silently releasing the advisory lock mid-migration. Storage operations use
    the pool via ``get_connection``.
    """
    return open_connection(settings.migration_postgres_url)


def init_connection_pool(settings: Settings) -> ConnectionPool:
    """Initialize the module-level connection pool (idempotent).

    Connections idle in autocommit so the pool never holds a transaction open;
    ``get_connection`` opens one around each borrowed block. A connection is checked when
    it is borrowed, so one that died in an outage is replaced instead of handed out.
    """
    global _pool
    if _pool is not None:
        return _pool
    if ConnectionPool is None:
        raise RuntimeError("psycopg-pool dependency is not installed")

    def _configure(conn: Any) -> None:
        conn.autocommit = True
        # Disable server-side prepared statements so the pool is safe behind
        # PgBouncer transaction pooling (connections are reassigned between
        # transactions and named prepared statements would not persist).
        conn.prepare_threshold = None

    _pool = ConnectionPool(
        conninfo=settings.postgres_url,
        min_size=settings.db_pool_min_size,
        max_size=settings.db_pool_max_size,
        max_waiting=20,
        timeout=POOL_WAIT_SECONDS,
        reconnect_timeout=RECONNECT_SECONDS,
        kwargs=dict(CONNECT_OPTIONS),
        configure=_configure,
        check=check_answers,
        open=True,
    )
    return _pool


def renew_connection_pool(settings: Settings) -> None:
    """After an outage: replace every pooled connection, and raise unless the pool works."""
    pool = init_connection_pool(settings)
    pool.drain()
    with pool.connection():
        pass


def close_connection_pool() -> None:
    """Close the module-level connection pool, if open."""
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextmanager
def get_connection() -> Iterator[Any]:
    """Borrow a pooled connection and run the block as one transaction.

    The block commits when it ends and rolls back when it raises. Locks taken
    inside it (``FOR UPDATE``, ``pg_advisory_xact_lock``) hold until then; the
    spending caps depend on that. Do no network work inside the block, and never
    borrow a second connection inside it. Raises if the pool has not been
    initialized via ``init_connection_pool``.
    """
    if _pool is None:
        raise RuntimeError("connection pool is not initialized; call init_connection_pool() first")
    with _pool.connection() as conn, conn.transaction():
        yield conn


@contextmanager
def owner_transaction(settings: Settings) -> Iterator[Any]:
    """Like ``get_connection``, for the few things that the studio's own account may not do."""
    if not database_access.is_limited(settings):
        with get_connection() as conn:
            yield conn
        return
    with db_connect(settings) as conn, conn.transaction():
        yield conn


def ensure_db_schema(settings: Settings) -> None:
    """Apply schema migrations, then set what the studio's own account may do."""
    migrations.apply_migrations(settings, connect=db_connect)
    database_access.apply(settings, connect=db_connect)


def _to_iso(value: Any) -> str:
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    return str(value)


def _json_to_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        return cast("dict[str, Any]", json.loads(value or "{}"))
    if isinstance(value, dict):
        return value
    return {}


def _json_to_list(value: Any) -> list[Any]:
    if isinstance(value, str):
        parsed = json.loads(value or "[]")
        return parsed if isinstance(parsed, list) else []
    if isinstance(value, list):
        return value
    return []


_DIAGNOSTIC_TABLES: tuple[str, ...] = (
    "productions",
    "production_scenes",
    "production_shots",
    "production_takes",
    "production_assets",
    "studio_spend_reservations",
    "studio_audit",
    "studio_benchmark_runs",
    "knowledge_packs",
    "knowledge_revisions",
    "knowledge_documents",
    "agent_action_events",
    "llm_usage_events",
)


_EXACT_COUNT_THRESHOLD = 200_000


def get_database_diagnostics(settings: Settings) -> dict[str, Any]:
    """Return non-sensitive PostgreSQL schema, pool, and table row-count diagnostics."""
    pool_info: dict[str, Any] = {
        "initialized": _pool is not None,
        "min_size": int(getattr(settings, "db_pool_min_size", 2)),
        "max_size": int(getattr(settings, "db_pool_max_size", 10)),
    }
    if _pool is not None and hasattr(_pool, "get_stats") and callable(_pool.get_stats):
        try:
            stats = _pool.get_stats()
            if isinstance(stats, dict):
                pool_info["pool_size"] = int(stats.get("pool_size", 0))
                pool_info["pool_available"] = int(stats.get("pool_available", 0))
                pool_info["requests_waiting"] = int(stats.get("requests_waiting", 0))
        except Exception as exc:
            logger.debug("failed to read db pool stats: %s", exc)

    table_counts: dict[str, int] = dict.fromkeys(_DIAGNOSTIC_TABLES, 0)
    latest_migration_version = "011"
    migration_count = 11
    try:
        scripts = migrations._load_migrations(migrations._migration_dir())
        if scripts:
            latest_migration_version = scripts[-1].version
            migration_count = len(scripts)
    except Exception as exc:
        logger.debug("failed to load migration scripts for diagnostics: %s", exc)

    try:
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                    SELECT version, COUNT(*) OVER () AS total_count
                    FROM schema_migrations
                    ORDER BY version DESC
                    LIMIT 1
                    """
            )
            mig_row = cur.fetchone()
            if mig_row:
                latest_migration_version = str(mig_row[0])
                migration_count = int(mig_row[1])

            cur.execute(
                """
                    SELECT relname, reltuples::bigint
                    FROM pg_class
                    WHERE relname = ANY(%s)
                    """,
                (list(_DIAGNOSTIC_TABLES),),
            )
            estimates: dict[str, int] = {}
            for row in cur.fetchall() or []:
                if row and len(row) >= 2:
                    estimates[str(row[0])] = int(row[1])
            # reltuples is only refreshed by ANALYZE/autovacuum, so a young
            # install reported 0 artifacts and 0 knowledge rows while holding
            # dozens. Count exactly unless a table is genuinely large; -1
            # means "never analyzed", which is treated as small.
            for name in _DIAGNOSTIC_TABLES:
                if name not in estimates:
                    continue
                estimate = estimates[name]
                if estimate < _EXACT_COUNT_THRESHOLD:
                    # Table names come from the fixed _DIAGNOSTIC_TABLES allowlist.
                    cur.execute(f"SELECT COUNT(*) FROM {name}")  # nosec B608
                    count_row = cur.fetchone()
                    table_counts[name] = int(count_row[0]) if count_row else 0
                else:
                    table_counts[name] = estimate
    except Exception as exc:
        logger.debug("failed to query table row counts for diagnostics: %s", exc)

    return {
        "pool": pool_info,
        "latest_migration_version": latest_migration_version,
        "migration_count": migration_count,
        "table_counts": table_counts,
        "retention_days_default": 90,
    }

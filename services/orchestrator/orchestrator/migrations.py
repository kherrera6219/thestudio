from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .settings import Settings

try:
    import psycopg
except ModuleNotFoundError:
    psycopg = None  # type: ignore[assignment]  # optional import


# Fixed advisory-lock id so concurrent orchestrator boots serialize on apply_migrations()
# instead of racing on the schema_migrations primary key.
MIGRATION_ADVISORY_LOCK_ID = 12345678


class MigrationRefused(RuntimeError):
    """The database is left as it is; the text is written for a person."""


@dataclass(frozen=True)
class MigrationScript:
    version: str
    name: str
    checksum: str
    sql: str


def _default_connect(settings: Settings) -> Any:
    if psycopg is None:
        raise RuntimeError("psycopg dependency is not installed")
    # Migrations connect via migration_postgres_url (Postgres directly), not
    # through PgBouncer: the session-level advisory lock taken in apply_migrations
    # would not survive transaction-pool backend reassignment. prepare_threshold=None
    # keeps parity with the pooled connection settings.
    return psycopg.connect(settings.migration_postgres_url, autocommit=True, prepare_threshold=None)


def _migration_dir() -> Path:
    return Path(__file__).resolve().parent / "migrations"


def _parse_version(path: Path) -> str:
    stem = path.stem
    if not stem.startswith("V"):
        raise RuntimeError(f"invalid migration filename (missing V prefix): {path.name}")
    token = stem[1:].split("_", 1)[0]
    if not token.isdigit():
        raise RuntimeError(f"invalid migration filename version: {path.name}")
    return token


def _load_migrations(migrations_dir: Path) -> list[MigrationScript]:
    scripts: list[MigrationScript] = []
    sorted_paths = sorted(
        migrations_dir.glob("V*.sql"),
        key=lambda p: (int(_parse_version(p)), p.name),
    )
    for path in sorted_paths:
        sql = path.read_text(encoding="utf-8")
        scripts.append(
            MigrationScript(
                version=_parse_version(path),
                name=path.name,
                checksum=hashlib.sha256(sql.encode("utf-8")).hexdigest(),
                sql=sql,
            )
        )
    return scripts


def _refuse_newer_database(applied: Iterable[str], scripts: list[MigrationScript]) -> None:
    """An older app must not write to data that a newer one has changed."""
    if not scripts:
        return
    # Only versions above the newest one count: a number that was never shipped here, or
    # whose file is gone, says nothing about the age of the data.
    shipped = int(scripts[-1].version)
    if any(version.isdigit() and int(version) > shipped for version in applied):
        raise MigrationRefused(
            "this studio's data was made by a newer version of theStudio. Nothing was changed. "
            "Install that version, or a newer one, to open it"
        )


def _copy_before_update(settings: Settings, from_version: str, to_version: str) -> None:
    """Keep the database as it is now, so that the update can be undone."""
    from . import studio_backup  # it imports storage_core, which imports this module

    try:
        studio_backup.before_update(settings, from_version, to_version)
    except Exception as exc:
        cause = str(exc) if isinstance(exc, studio_backup.BackupError) else type(exc).__name__
        raise MigrationRefused(
            "theStudio did not update its data, because it could not save a copy first: "
            f"{cause}. Nothing was changed. It tries again by itself once this is fixed"
        ) from exc


def apply_migrations(
    settings: Settings,
    *,
    connect: Callable[[Settings], Any] | None = None,
    migrations_dir: Path | None = None,
) -> None:
    """Bring the database up to this version of the app, one transaction per script.

    A script and its ``schema_migrations`` row are saved together or not at all, so a
    failed update continues where it stopped. Data that already exists is backed up first.
    """
    connector = connect or _default_connect
    directory = migrations_dir or _migration_dir()
    scripts = _load_migrations(directory)

    with connector(settings) as conn, conn.cursor() as cur:
        # Serialize concurrent migration runs. The lock is held for the duration of
        # the migration work and released in the finally block (also released on
        # connection close, but we release explicitly to free it promptly).
        cur.execute("SELECT pg_advisory_lock(%s)", (MIGRATION_ADVISORY_LOCK_ID,))
        try:
            cur.execute(
                """
                    CREATE TABLE IF NOT EXISTS schema_migrations (
                        version TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        checksum TEXT NOT NULL,
                        applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                    """
            )
            cur.execute("SELECT version, checksum FROM schema_migrations")
            applied_rows = cur.fetchall() or []
            applied_checksums = {row[0]: row[1] for row in applied_rows}

            _refuse_newer_database(applied_checksums, scripts)

            pending: list[MigrationScript] = []
            for script in scripts:
                existing_checksum = applied_checksums.get(script.version)
                if existing_checksum is not None:
                    if existing_checksum != script.checksum:
                        raise RuntimeError(
                            "migration checksum mismatch for "
                            f"version {script.version} ({script.name})"
                        )
                    continue
                pending.append(script)

            if pending and applied_checksums:
                newest = max(applied_checksums, key=lambda v: int(v) if v.isdigit() else -1)
                _copy_before_update(settings, newest, pending[-1].version)

            for script in pending:
                # The connection is in autocommit: the advisory lock belongs to the
                # session and is not released by these transactions.
                with conn.transaction():
                    cur.execute(script.sql)
                    cur.execute(
                        """
                            INSERT INTO schema_migrations (version, name, checksum)
                            VALUES (%s, %s, %s)
                            """,
                        (script.version, script.name, script.checksum),
                    )
        finally:
            cur.execute("SELECT pg_advisory_unlock(%s)", (MIGRATION_ADVISORY_LOCK_ID,))

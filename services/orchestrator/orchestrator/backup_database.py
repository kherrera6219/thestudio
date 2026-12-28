"""backup_database.py: the database's rows into a backup's files, and back."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Final

from . import backup_files, storage_audit, storage_jobs, studio_deletion
from .settings import Settings
from .storage_core import db_connect

_IDENTIFIER: Final[re.Pattern[str]] = re.compile(r"[a-z_][a-z0-9_]*")
SPEND: Final[str] = "studio_spend_reservations"

_LOCK_TIMEOUT: Final[str] = "30s"
# Facts about now, not about the films: a restore leaves them as they are.
KEPT_TABLES: Final[frozenset[str]] = storage_audit.TABLES | {
    "studio_upkeep",
    "studio_idempotency",
}


def list_tables(cur: Any) -> dict[str, list[str]]:
    """Every table with the columns that can be written (not the computed ones)."""
    cur.execute(
        """
        SELECT c.table_name, c.column_name
        FROM information_schema.columns c
        JOIN information_schema.tables t USING (table_schema, table_name)
        WHERE c.table_schema = current_schema() AND t.table_type = 'BASE TABLE'
          AND c.is_generated = 'NEVER' AND c.table_name <> 'schema_migrations'
        ORDER BY c.table_name, c.ordinal_position
        """
    )
    tables: dict[str, list[str]] = {}
    for table, column in cur.fetchall():
        tables.setdefault(str(table), []).append(str(column))
    return tables


def schema_version(cur: Any) -> str:
    cur.execute("SELECT max(version) FROM schema_migrations")
    row = cur.fetchone()
    return str(row[0] or "") if row else ""


def identifier(name: str) -> str:
    """A table or column name that is safe to put in a statement."""
    if not _IDENTIFIER.fullmatch(name):
        raise backup_files.BackupError(f"unexpected database name {name!r}")
    return f'"{name}"'


def _columns(names: list[str]) -> str:
    return ", ".join(identifier(name) for name in names)


def dump_database(settings: Settings, folder: Path) -> dict[str, Any]:
    folder.mkdir()
    tables: list[dict[str, Any]] = []
    with db_connect(settings) as conn, conn.transaction(), conn.cursor() as cur:
        # One view of the whole database, whatever the studio writes meanwhile.
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        version = schema_version(cur)
        for table, columns in list_tables(cur).items():
            backup_files.go_on()
            digest = hashlib.sha256()
            path = folder / f"{table}.copy"
            statement = f"COPY {identifier(table)} ({_columns(columns)}) TO STDOUT"
            with path.open("wb") as out, cur.copy(statement) as copy:
                for block in copy:
                    out.write(block)
                    digest.update(block)
                backup_files.to_disk(out)
            tables.append(
                {
                    "table": table,
                    "columns": columns,
                    "rows": max(0, cur.rowcount),
                    "bytes": path.stat().st_size,
                    "sha256": digest.hexdigest(),
                }
            )
    return {"schema_version": version, "tables": tables}


def check_fits(cur: Any, database: dict[str, Any]) -> dict[str, list[str]]:
    """The tables of this studio, once it is clear that the backup fits them."""
    current = schema_version(cur)
    if str(database["schema_version"]) > current:
        raise backup_files.BackupError(
            "this backup was made by a newer version of theStudio; update the app first"
        )
    known = list_tables(cur)
    for item in database["tables"]:
        lost = set(item["columns"]) - set(known.get(item["table"], []))
        if lost:
            raise backup_files.BackupError(
                f"this backup does not fit this version of theStudio (table {item['table']})"
            )
    needed = {"studio_jobs", "studio_deleted_productions", *storage_audit.TABLES}
    if "job_id" not in known.get(SPEND, []) or needed - set(known):
        raise backup_files.BackupError(
            "theStudio has not finished updating its data; restore after that"
        )
    return known


def _keep_spend(cur: Any, columns: list[str]) -> None:
    """Set the current spend record aside until the backup is loaded."""
    kept = ", ".join(f"r.{identifier(name)}" for name in columns)
    cur.execute(
        f"CREATE TEMP TABLE kept_spend ON COMMIT DROP AS "  # nosec B608
        f"SELECT {kept}, p.title AS title_now FROM {SPEND} r "
        f"LEFT JOIN productions p USING (production_id)"
    )


def _merge_spend(cur: Any, columns: list[str]) -> None:
    """Add the spending the backup does not know about: a restore gives no money back.

    A row in both keeps its later state (closed over open). When both are closed, the one
    that counts for more stays, so the caps never see less than before.
    """
    # Backups from before V020 do not say who a row was for.
    cur.execute(
        """
        UPDATE studio_spend_reservations r
        SET production_ref = r.production_id,
            production_title = (
                SELECT p.title FROM productions p WHERE p.production_id = r.production_id
            )
        WHERE r.production_ref IS NULL AND r.production_id IS NOT NULL
        """
    )
    # Links are not checked while loading, so check these here. A kept row finds its
    # production again when that one is back, and loses the link when it is gone.
    cur.execute(
        """
        UPDATE studio_spend_reservations r SET production_id = NULL
        WHERE r.production_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM productions p WHERE p.production_id = r.production_id)
        """
    )
    cur.execute(
        """
        UPDATE kept_spend k
        SET production_ref = COALESCE(k.production_ref, k.production_id),
            production_title = COALESCE(k.title_now, k.production_title),
            production_id = (
                SELECT p.production_id FROM productions p
                WHERE p.production_id = COALESCE(k.production_ref, k.production_id)
            )
        """
    )
    cur.execute(
        """
        DELETE FROM kept_spend k USING studio_spend_reservations r
        WHERE r.reservation_id = k.reservation_id AND NOT (
            (r.status = 'reserved' AND k.status <> 'reserved')
            OR (r.status <> 'reserved' AND k.status = 'settled'
                AND k.actual_usd > COALESCE(r.actual_usd, 0))
        )
        """
    )
    # A production's total in the backup holds only what was settled by then.
    cur.execute(
        """
        UPDATE productions p SET cost_actual_usd = p.cost_actual_usd + later.usd
        FROM (
            SELECT k.production_id, SUM(
                k.actual_usd
                - CASE WHEN r.status = 'settled' THEN COALESCE(r.actual_usd, 0) ELSE 0 END
            ) AS usd
            FROM kept_spend k LEFT JOIN studio_spend_reservations r USING (reservation_id)
            WHERE k.status = 'settled'
            GROUP BY k.production_id
        ) later
        WHERE p.production_id = later.production_id AND later.usd > 0
        """
    )
    cur.execute(
        "DELETE FROM studio_spend_reservations r USING kept_spend k "
        "WHERE r.reservation_id = k.reservation_id"
    )
    names = _columns(columns)
    cur.execute(f"INSERT INTO {SPEND} ({names}) SELECT {names} FROM kept_spend")  # nosec B608


def _restored_log(cur: Any, folder: Path, database: dict[str, Any]) -> list[dict[str, Any]] | None:
    """The backup's own activity log; None for a backup from before there was one."""
    item = next((t for t in database["tables"] if t["table"] == "studio_audit"), None)
    if item is None:
        return None
    cur.execute("CREATE TEMP TABLE restored_audit (LIKE studio_audit) ON COMMIT DROP")
    _copy_in(cur, "restored_audit", item["columns"], folder / "studio_audit.copy")
    return storage_audit.read_rows(cur, "restored_audit")


def _copy_in(cur: Any, table: str, columns: list[str], path: Path) -> int:
    """Load a table's file. Returns how many rows it held."""
    statement = f"COPY {identifier(table)} ({_columns(columns)}) FROM STDIN"
    with cur.copy(statement) as copy:
        for block in backup_files.blocks(path):
            copy.write(block)
    return int(cur.rowcount)


def load_database(settings: Settings, folder: Path, database: dict[str, Any]) -> dict[str, int]:
    """Replace every table's rows in one transaction, and keep the spend made since.
    Returns how many rows each table's file held.

    The activity log is never replaced: it goes on, with an entry that says what was restored.
    """
    with db_connect(settings) as conn, conn.transaction(), conn.cursor() as cur:
        known = check_fits(cur, database)
        known = {t: cols for t, cols in known.items() if t not in KEPT_TABLES}
        cur.execute(f"SET LOCAL lock_timeout = '{_LOCK_TIMEOUT}'")
        # Rows arrive table by table, so links between tables are checked by the backup's
        # own consistency, not row by row.
        cur.execute("SET LOCAL session_replication_role = replica")
        # Nothing may be spent between setting the spend record aside and emptying it.
        cur.execute(f"LOCK TABLE {_columns(list(known))} IN ACCESS EXCLUSIVE MODE")
        _keep_spend(cur, known[SPEND])
        storage_jobs.keep_maintenance(cur)
        studio_deletion.before_restore(cur)
        cur.execute(f"TRUNCATE {_columns(list(known))}")
        rows = {
            item["table"]: _copy_in(
                cur, item["table"], item["columns"], folder / f"{item['table']}.copy"
            )
            for item in database["tables"]
            if item["table"] not in KEPT_TABLES
        }
        _merge_spend(cur, known[SPEND])
        storage_jobs.after_restore(cur)
        studio_deletion.after_restore(cur)
        _move_counters(cur, known)
        restored = _restored_log(cur, folder, database)
        storage_audit.after_restore(cur, folder.parent.name, restored)
    return rows


def _move_counters(cur: Any, tables: dict[str, list[str]]) -> None:
    """New rows must get numbers after the restored ones."""
    cur.execute(
        """
        SELECT table_name, column_name FROM information_schema.columns
        WHERE table_schema = current_schema() AND column_default LIKE 'nextval(%'
        """
    )
    for table, column in cur.fetchall():
        if table not in tables:
            continue
        name = identifier(column)
        cur.execute(
            f"SELECT setval(pg_get_serial_sequence(%s, %s), "  # nosec B608
            f"GREATEST(COALESCE(max({name}), 0), 1), max({name}) IS NOT NULL) "
            f"FROM {identifier(table)}",
            (table, column),
        )

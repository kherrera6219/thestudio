"""studio_backup.py: copy the whole studio to a folder on the PC, and bring it back.

A backup is one folder: ``manifest.json``, one file per database table, and every file in
object storage. It is written as ``<name>.partial`` and renamed when it is complete, so a
folder without that ending is always a whole backup. API keys are not part of it.

Restoring checks every file against the manifest first, then adds the missing media, and
replaces the database in one transaction: it either all changes or nothing does. The
database as it was is saved as a backup of its own before that. Money stays spent: the
spend recorded since the backup is kept. The activity log is not rolled back either.

A backup of the database alone is also made before an update changes the data
(``before_update``, called by ``migrations.py``). Restoring one leaves all media in place.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from shared_runtime.atomic_io import atomic_write_json

from . import object_store, storage_audit, storage_jobs, studio_deletion
from .settings import Settings
from .storage_core import db_connect

LOGGER = logging.getLogger(__name__)

FORMAT: Final[int] = 1
# The compose file mounts this folder from the PC, so a backup outlives the containers.
DEFAULT_FOLDER: Final[str] = "/app/output/backups"
_NAME: Final[re.Pattern[str]] = re.compile(
    r"studio-(?:backup|before-restore|before-update)-\d{8}-\d{6}"
)
_IDENTIFIER: Final[re.Pattern[str]] = re.compile(r"[a-z_][a-z0-9_]*")
_SPEND: Final[str] = "studio_spend_reservations"
_CHUNK: Final[int] = 1024 * 1024
_SPARE_BYTES: Final[int] = 200_000_000
_LOCK_TIMEOUT: Final[str] = "30s"


class BackupError(RuntimeError):
    """A backup or a restore could not be done; the text is written for a person."""


def backup_folder() -> Path:
    return Path(os.getenv("STUDIO_BACKUP_DIR", "").strip() or DEFAULT_FOLDER)


def shown_folder() -> str:
    """Where the backups are on the PC, for the console."""
    host = os.getenv("STUDIO_OUTPUT_HOST_ROOT", "").strip()
    if not host or os.getenv("STUDIO_BACKUP_DIR", "").strip():
        return str(backup_folder())
    return f"{host.rstrip('/').rstrip(chr(92))}{chr(92) if chr(92) in host else '/'}backups"


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------


def _tables(cur: Any) -> dict[str, list[str]]:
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


def _schema_version(cur: Any) -> str:
    cur.execute("SELECT max(version) FROM schema_migrations")
    row = cur.fetchone()
    return str(row[0] or "") if row else ""


def _identifier(name: str) -> str:
    """A table or column name that is safe to put in a statement."""
    if not _IDENTIFIER.fullmatch(name):
        raise BackupError(f"unexpected database name {name!r}")
    return f'"{name}"'


def _columns(names: list[str]) -> str:
    return ", ".join(_identifier(name) for name in names)


def _dump_database(settings: Settings, folder: Path) -> dict[str, Any]:
    folder.mkdir()
    tables: list[dict[str, Any]] = []
    with db_connect(settings) as conn, conn.transaction(), conn.cursor() as cur:
        # One view of the whole database, whatever the studio writes meanwhile.
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        version = _schema_version(cur)
        for table, columns in _tables(cur).items():
            digest = hashlib.sha256()
            path = folder / f"{table}.copy"
            statement = f"COPY {_identifier(table)} ({_columns(columns)}) TO STDOUT"
            with path.open("wb") as out, cur.copy(statement) as copy:
                for block in copy:
                    out.write(block)
                    digest.update(block)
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


def _check_fits(cur: Any, database: dict[str, Any]) -> dict[str, list[str]]:
    """The tables of this studio, once it is clear that the backup fits them."""
    current = _schema_version(cur)
    if str(database["schema_version"]) > current:
        raise BackupError(
            "this backup was made by a newer version of theStudio; update the app first"
        )
    known = _tables(cur)
    for item in database["tables"]:
        lost = set(item["columns"]) - set(known.get(item["table"], []))
        if lost:
            raise BackupError(
                f"this backup does not fit this version of theStudio (table {item['table']})"
            )
    needed = {"studio_jobs", "studio_deleted_productions", *storage_audit.TABLES}
    if "job_id" not in known.get(_SPEND, []) or needed - set(known):
        raise BackupError("theStudio has not finished updating its data; restore after that")
    return known


def _keep_spend(cur: Any, columns: list[str]) -> None:
    """Set the current spend record aside until the backup is loaded."""
    kept = ", ".join(f"r.{_identifier(name)}" for name in columns)
    cur.execute(
        f"CREATE TEMP TABLE kept_spend ON COMMIT DROP AS "  # nosec B608
        f"SELECT {kept}, p.title AS title_now FROM {_SPEND} r "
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
    cur.execute(f"INSERT INTO {_SPEND} ({names}) SELECT {names} FROM kept_spend")  # nosec B608


def _restored_log(cur: Any, folder: Path, database: dict[str, Any]) -> list[dict[str, Any]] | None:
    """The backup's own activity log; None for a backup from before there was one."""
    item = next((t for t in database["tables"] if t["table"] == "studio_audit"), None)
    if item is None:
        return None
    cur.execute("CREATE TEMP TABLE restored_audit (LIKE studio_audit) ON COMMIT DROP")
    _copy_in(cur, "restored_audit", item["columns"], folder / "studio_audit.copy")
    return storage_audit.read_rows(cur, "restored_audit")


def _copy_in(cur: Any, table: str, columns: list[str], path: Path) -> None:
    statement = f"COPY {_identifier(table)} ({_columns(columns)}) FROM STDIN"
    with cur.copy(statement) as copy:
        for block in _blocks(path):
            copy.write(block)


def _load_database(settings: Settings, folder: Path, database: dict[str, Any]) -> None:
    """Replace every table's rows in one transaction, and keep the spend made since.

    The activity log is never replaced: it goes on, with an entry that says what was restored.
    """
    with db_connect(settings) as conn, conn.transaction(), conn.cursor() as cur:
        known = _check_fits(cur, database)
        known = {t: cols for t, cols in known.items() if t not in storage_audit.TABLES}
        cur.execute(f"SET LOCAL lock_timeout = '{_LOCK_TIMEOUT}'")
        # Rows arrive table by table, so links between tables are checked by the backup's
        # own consistency, not row by row.
        cur.execute("SET LOCAL session_replication_role = replica")
        # Nothing may be spent between setting the spend record aside and emptying it.
        cur.execute(f"LOCK TABLE {_columns(list(known))} IN ACCESS EXCLUSIVE MODE")
        _keep_spend(cur, known[_SPEND])
        storage_jobs.keep_maintenance(cur)
        studio_deletion.before_restore(cur)
        cur.execute(f"TRUNCATE {_columns(list(known))}")
        for item in database["tables"]:
            if item["table"] not in storage_audit.TABLES:
                _copy_in(cur, item["table"], item["columns"], folder / f"{item['table']}.copy")
        _merge_spend(cur, known[_SPEND])
        storage_jobs.after_restore(cur)
        studio_deletion.after_restore(cur)
        _move_counters(cur, known)
        restored = _restored_log(cur, folder, database)
        storage_audit.after_restore(cur, folder.parent.name, restored)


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
        name = _identifier(column)
        cur.execute(
            f"SELECT setval(pg_get_serial_sequence(%s, %s), "  # nosec B608
            f"GREATEST(COALESCE(max({name}), 0), 1), max({name}) IS NOT NULL) "
            f"FROM {_identifier(table)}",
            (table, column),
        )


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------


def _blocks(path: Path) -> Iterator[bytes]:
    with path.open("rb") as handle:
        while block := handle.read(_CHUNK):
            yield block


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    for block in _blocks(path):
        digest.update(block)
    return digest.hexdigest()


def _copy_media(settings: Settings, folder: Path) -> list[dict[str, Any]]:
    """Every stored file, under a number: storage keys are not all valid Windows names."""
    folder.mkdir()
    if not settings.object_storage_enabled:
        return []
    stored = object_store.list_objects(settings)
    needed = sum(size for _key, size in stored) + _SPARE_BYTES
    free = shutil.disk_usage(folder).free
    if needed > free:
        raise BackupError(
            f"not enough disk space: the backup needs {needed / 1e9:.1f} GB "
            f"and {free / 1e9:.1f} GB is free"
        )
    media: list[dict[str, Any]] = []
    for number, (key, _size) in enumerate(stored, start=1):
        opened = object_store.open_object(settings, key)
        if opened is None:
            continue  # deleted since the list was made
        name = f"{number:06d}"
        digest = hashlib.sha256()
        with (folder / name).open("wb") as out:
            for block in opened.chunks:
                out.write(block)
                digest.update(block)
        media.append(
            {
                "file": name,
                "key": key,
                "content_type": opened.content_type,
                "bytes": (folder / name).stat().st_size,
                "sha256": digest.hexdigest(),
            }
        )
    return media


def _load_media(settings: Settings, folder: Path, media: list[dict[str, Any]]) -> int:
    """Put back the files that are gone. A stored file never changes, so the others stay."""
    if not media:
        return 0
    if not settings.object_storage_enabled:
        raise BackupError("this backup holds media, and object storage is turned off")
    object_store.ensure_bucket(settings)
    have = dict(object_store.list_objects(settings))
    added = 0
    for item in media:
        if have.get(item["key"]) == item["bytes"]:
            continue
        object_store.put_file(
            settings, item["key"], str(folder / item["file"]), content_type=item["content_type"]
        )
        added += 1
    return added


# ---------------------------------------------------------------------------
# Backups
# ---------------------------------------------------------------------------


def _new_folder(kind: str) -> Path:
    root = backup_folder()
    try:
        root.mkdir(parents=True, exist_ok=True)
        for leftover in root.glob("studio-*.partial"):
            shutil.rmtree(leftover, ignore_errors=True)
        while (folder := root / f"studio-{kind}-{datetime.now(UTC):%Y%m%d-%H%M%S}").exists():
            time.sleep(0.2)  # one was made this very second
        partial = folder.with_name(f"{folder.name}.partial")
        partial.mkdir()
    except OSError as exc:
        raise BackupError(
            f"the studio can't write to the backup folder {shown_folder()} ({exc.strerror})"
        ) from exc
    return partial


def _create(
    settings: Settings, kind: str, *, with_media: bool, update: dict[str, str] | None = None
) -> dict[str, Any]:
    partial = _new_folder(kind)
    try:
        database = _dump_database(settings, partial / "database")
        media = _copy_media(settings, partial / "media") if with_media else []
        manifest = {
            "format": FORMAT,
            "created_at": datetime.now(UTC).isoformat(),
            "with_media": with_media,
            "database": database,
            "media": media,
        }
        if update:
            manifest["update"] = update
        atomic_write_json(partial / "manifest.json", manifest)
        folder = partial.with_name(partial.name.removesuffix(".partial"))
        partial.rename(folder)
    except OSError as exc:
        shutil.rmtree(partial, ignore_errors=True)
        raise BackupError(f"the backup could not be written: {exc.strerror or exc}") from exc
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    LOGGER.info("backup %s made: %d media files", folder.name, len(media))
    return _summary(folder.name, manifest)


def create_backup(settings: Settings) -> dict[str, Any]:
    """Copy the database and all media. Returns what the console shows about it."""
    return _create(settings, "backup", with_media=True)


def _fingerprint(settings: Settings) -> str:
    """Changes when any row is added, changed or removed, without reading the contents."""
    digest = hashlib.sha256()
    with db_connect(settings) as conn, conn.cursor() as cur:
        for table in _tables(cur):
            # xmin is the transaction that wrote the row.
            cur.execute(
                f"SELECT count(*), sum(xmin::text::bigint) FROM {_identifier(table)}"  # nosec B608
            )
            digest.update(f"{table}:{cur.fetchone()}".encode())
    return digest.hexdigest()


def before_update(settings: Settings, from_version: str, to_version: str) -> str | None:
    """Copy the database before migrations change it. Returns the backup's name.

    A failing update is tried again every few seconds and at every start: while the data
    has not changed, the backup made the first time is used. Media is left out, because
    migrations never touch it. Without a backup folder (nothing is mounted and none is
    set) there is nowhere to put it, so the update goes ahead without one.
    """
    set_by_hand = os.getenv("STUDIO_BACKUP_DIR", "").strip()
    if not set_by_hand and not Path(DEFAULT_FOLDER).parent.is_dir():
        LOGGER.warning(
            "no backup folder is set up (STUDIO_BACKUP_DIR); the data is updated without a copy"
        )
        return None
    update = {"from": from_version, "to": to_version, "data": _fingerprint(settings)}
    for item in list_backups():
        if _manifest(backup_folder() / item["name"]).get("update") == update:
            return str(item["name"])
    made = _create(settings, "before-update", with_media=False, update=update)
    return str(made["name"])


def _summary(name: str, manifest: dict[str, Any]) -> dict[str, Any]:
    tables = manifest["database"]["tables"]
    media = manifest["media"]
    return {
        "name": name,
        "created_at": manifest["created_at"],
        "with_media": bool(manifest["with_media"]),
        "productions": next((t["rows"] for t in tables if t["table"] == "productions"), 0),
        "media_files": len(media),
        "bytes": sum(int(item["bytes"]) for item in [*tables, *media]),
    }


def _manifest(folder: Path) -> dict[str, Any]:
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        if manifest["format"] != FORMAT:
            raise BackupError("this backup was made in a format this version can't read")
        _summary(folder.name, manifest)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise BackupError("this backup's manifest is missing or damaged") from exc
    return dict(manifest)


def list_backups() -> list[dict[str, Any]]:
    """The whole backups in the folder, newest first."""
    found = []
    root = backup_folder()
    if not root.is_dir():
        return []
    for folder in root.iterdir():
        if not _NAME.fullmatch(folder.name):
            continue
        try:
            found.append(_summary(folder.name, _manifest(folder)))
        except BackupError:
            LOGGER.warning("backup %s can't be read", folder.name, exc_info=True)
    return sorted(found, key=lambda item: str(item["created_at"]), reverse=True)


def _check_files(folder: Path, manifest: dict[str, Any]) -> None:
    files = [
        (folder / "database" / f"{item['table']}.copy", item)
        for item in manifest["database"]["tables"]
    ]
    files += [(folder / "media" / str(item["file"]), item) for item in manifest["media"]]
    for path, item in files:
        inside = path.resolve().is_relative_to(folder.resolve())
        if not inside or not path.is_file() or _digest(path) != item["sha256"]:
            raise BackupError(
                f"this backup is damaged ({path.parent.name}/{path.name}); nothing was changed"
            )


def restore_backup(settings: Settings, name: str) -> dict[str, Any]:
    """Bring the studio back to a backup. The state before it is kept as another backup."""
    if not _NAME.fullmatch(name):
        raise BackupError("there is no backup with that name")
    folder = backup_folder() / name
    if not folder.is_dir():
        raise BackupError("there is no backup with that name")
    manifest = _manifest(folder)
    _check_files(folder, manifest)
    with db_connect(settings) as conn, conn.cursor() as cur:
        _check_fits(cur, manifest["database"])
    before = _create(settings, "before-restore", with_media=False)
    added = _load_media(settings, folder / "media", manifest["media"])
    _load_database(settings, folder / "database", manifest["database"])
    LOGGER.info("backup %s restored: %d media files put back", name, added)
    return {**_summary(name, manifest), "media_added": added, "saved_before": before["name"]}

"""studio_backup.py: copy the whole studio to a folder on the PC, and bring it back.

A backup is one folder: ``manifest.json`` and one file per database table. It is written as
``<name>.partial`` and renamed when it is complete, so a folder without that ending is always
a whole backup. API keys are not part of it, and none are needed to restore one.

Media files are kept once, next to the backups, in ``media-pool/ab/<sha256>``; a manifest
names the ones its backup needs (format 2). So another backup adds only new files. Backups
from before that hold their own media under numbers (format 1) and still restore. One without
media is still written as format 1, so that the app from before an update can read it.

Restoring checks every file against the manifest first, then adds the missing media, and
replaces the database in one transaction: it either all changes or nothing does. The
database as it was is saved as a backup of its own before that. Money stays spent: the
spend recorded since the backup is kept. The activity log is not rolled back either.

A backup of the database alone is also made before an update changes the data
(``before_update``, called by ``migrations.py``). Restoring one leaves all media in place.

``prune`` keeps a number of backups of each kind (``KEEP_*``) and then removes pool files that
no manifest names. It never touches a backup that a person made.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import threading
import time
from collections.abc import Iterator, Sequence
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

from shared_runtime.atomic_io import atomic_write_json

from . import object_store, storage_audit, storage_jobs, studio_deletion
from .settings import Settings
from .storage_core import db_connect

LOGGER = logging.getLogger(__name__)

FORMAT: Final[int] = 2
# Everything in the backup's own folder: written before 2026-12-26, and without media today.
WHOLE_FOLDER: Final[int] = 1
POOL: Final[str] = "media-pool"
KEEP_DAILY: Final[int] = 7
KEEP_WEEKLY: Final[int] = 4
# Copies made before an update or a restore: the newest few, and any that is still recent.
KEEP_BEFORE: Final[int] = 3
KEEP_BEFORE_DAYS: Final[int] = 30
# A pool file without a manifest may be one that is being brought back from a second copy.
_ORPHAN_AGE: Final[timedelta] = timedelta(days=1)
# The compose file mounts this folder from the PC, so a backup outlives the containers.
DEFAULT_FOLDER: Final[str] = "/app/output/backups"
_NAME: Final[re.Pattern[str]] = re.compile(
    r"studio-(?:backup|before-restore|before-update)-\d{8}-\d{6}"
)
_SHA256: Final[re.Pattern[str]] = re.compile(r"[0-9a-f]{64}")
_IDENTIFIER: Final[re.Pattern[str]] = re.compile(r"[a-z_][a-z0-9_]*")
_SPEND: Final[str] = "studio_spend_reservations"
_CHUNK: Final[int] = 1024 * 1024
_SPARE_BYTES: Final[int] = 200_000_000
_LOCK_TIMEOUT: Final[str] = "30s"
# Facts about now, not about the films: a restore leaves them as they are.
_KEPT_TABLES: Final[frozenset[str]] = storage_audit.TABLES | {
    "studio_upkeep",
    "studio_idempotency",
}

# Set when the studio shuts down: a copy in a thread can't be cancelled, so it asks.
stop_signal: ContextVar[threading.Event | None] = ContextVar("backup_stop", default=None)


class BackupError(RuntimeError):
    """A backup or a restore could not be done; the text is written for a person."""


def go_on() -> None:
    """Called between two files. Raises when the studio is shutting down."""
    stop = stop_signal.get()
    if stop is not None and stop.is_set():
        raise BackupError("it was cut short because theStudio was shut down")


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
            go_on()
            digest = hashlib.sha256()
            path = folder / f"{table}.copy"
            statement = f"COPY {_identifier(table)} ({_columns(columns)}) TO STDOUT"
            with path.open("wb") as out, cur.copy(statement) as copy:
                for block in copy:
                    out.write(block)
                    digest.update(block)
                _to_disk(out)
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


def _copy_in(cur: Any, table: str, columns: list[str], path: Path) -> int:
    """Load a table's file. Returns how many rows it held."""
    statement = f"COPY {_identifier(table)} ({_columns(columns)}) FROM STDIN"
    with cur.copy(statement) as copy:
        for block in _blocks(path):
            copy.write(block)
    return int(cur.rowcount)


def load_database(settings: Settings, folder: Path, database: dict[str, Any]) -> dict[str, int]:
    """Replace every table's rows in one transaction, and keep the spend made since.
    Returns how many rows each table's file held.

    The activity log is never replaced: it goes on, with an entry that says what was restored.
    """
    with db_connect(settings) as conn, conn.transaction(), conn.cursor() as cur:
        known = _check_fits(cur, database)
        known = {t: cols for t, cols in known.items() if t not in _KEPT_TABLES}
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
        rows = {
            item["table"]: _copy_in(
                cur, item["table"], item["columns"], folder / f"{item['table']}.copy"
            )
            for item in database["tables"]
            if item["table"] not in _KEPT_TABLES
        }
        _merge_spend(cur, known[_SPEND])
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


def is_right(path: Path, sha256: str) -> bool:
    return path.is_file() and _digest(path) == sha256


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    for block in _blocks(path):
        digest.update(block)
    return digest.hexdigest()


def _to_disk(out: Any) -> None:
    """Wait until the disk has it: a manifest must never name a file that a crash emptied."""
    out.flush()
    os.fsync(out.fileno())


def _pool_file(root: Path, sha256: str) -> Path:
    if not _SHA256.fullmatch(sha256):
        raise BackupError("this backup is damaged (its manifest names no valid media file)")
    return root / POOL / sha256[:2] / sha256


def media_file(folder: Path, manifest: dict[str, Any], item: dict[str, Any]) -> Path:
    """Where one media file of a backup is, in either format."""
    if manifest["format"] == WHOLE_FOLDER:
        return folder / "media" / str(item["file"])
    return _pool_file(folder.parent, str(item["sha256"]))


def is_whole(path: Path, size: int) -> bool:
    try:
        return path.stat().st_size == size
    except OSError:
        return False


def _copied_before(root: Path) -> dict[tuple[str, int, str], dict[str, Any]]:
    """The media of the newest backup in the pool, by key, size and ETag."""
    for item in list_backups():
        manifest = read_manifest(root / item["name"])
        if manifest["format"] == FORMAT:
            return {(m["key"], m["bytes"], m["etag"]): m for m in manifest["media"] if m["etag"]}
    return {}


def _require_space(root: Path, needed: int) -> None:
    if needed > shutil.disk_usage(root).free:
        prune()  # what a run that broke off left behind
    free = shutil.disk_usage(root).free
    if needed > free:
        raise BackupError(
            f"not enough disk space: the backup needs {needed / 1e9:.1f} GB "
            f"and {free / 1e9:.1f} GB is free"
        )


def _plan_media(
    settings: Settings, root: Path
) -> list[tuple[object_store.Stored, dict[str, Any] | None]]:
    """Every stored file, with its entry from the last backup when it is in the pool."""
    if not settings.object_storage_enabled:
        return []
    before = _copied_before(root)
    plan = []
    for stored in object_store.list_stored(settings):
        known = before.get((stored.key, stored.size, stored.etag))
        if known and not is_whole(_pool_file(root, known["sha256"]), stored.size):
            known = None
        plan.append((stored, known))
    return plan


def _database_bytes(settings: Settings) -> int:
    with db_connect(settings) as conn, conn.cursor() as cur:
        cur.execute("SELECT pg_database_size(current_database())")
        return int(cur.fetchone()[0])


def _copy_media(
    settings: Settings,
    root: Path,
    plan: list[tuple[object_store.Stored, dict[str, Any] | None]],
) -> tuple[list[dict[str, Any]], int]:
    """Bring the pool up to date. Returns the manifest's list and how many bytes were added."""
    media: list[dict[str, Any]] = []
    added = 0
    for stored, known in plan:
        go_on()
        if known is not None:
            media.append(known)
            continue
        opened = object_store.open_object(settings, stored.key)
        if opened is None:
            continue  # deleted since the list was made
        pool = root / POOL
        pool.mkdir(exist_ok=True)
        # One backup runs at a time, so one name is enough; a crash leaves at most this file.
        fresh = pool / "incoming.partial"
        digest = hashlib.sha256()
        try:
            with fresh.open("wb") as out:
                for block in opened.chunks:
                    out.write(block)
                    digest.update(block)
                _to_disk(out)
        except BaseException:
            fresh.unlink(missing_ok=True)
            raise
        size = fresh.stat().st_size
        place = _pool_file(root, digest.hexdigest())
        place.parent.mkdir(exist_ok=True)
        added += 0 if place.exists() else size
        # Also over a file that is there: this one is certain to be right.
        fresh.replace(place)
        media.append(
            {
                "key": stored.key,
                "content_type": opened.content_type,
                "bytes": size,
                "sha256": digest.hexdigest(),
                "etag": stored.etag if size == stored.size else "",
            }
        )
    return media, added


def _load_media(settings: Settings, folder: Path, manifest: dict[str, Any]) -> int:
    """Put back the files that are gone. A stored file never changes, so the others stay."""
    media = manifest["media"]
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
            settings,
            item["key"],
            str(media_file(folder, manifest, item)),
            content_type=item["content_type"],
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
    settings: Settings,
    kind: str,
    *,
    with_media: bool,
    scheduled: bool = False,
    update: dict[str, str] | None = None,
) -> dict[str, Any]:
    partial = _new_folder(kind)
    root = partial.parent
    try:
        plan = _plan_media(settings, root) if with_media else []
        needed = sum(stored.size for stored, known in plan if known is None)
        _require_space(root, needed + _database_bytes(settings) + _SPARE_BYTES)
        database = _dump_database(settings, partial / "database")
        media, added = _copy_media(settings, root, plan)
        manifest = {
            "format": FORMAT if with_media else WHOLE_FOLDER,
            "created_at": datetime.now(UTC).isoformat(),
            "with_media": with_media,
            "scheduled": scheduled,
            "database": database,
            "media": media,
            "added_bytes": added + sum(t["bytes"] for t in database["tables"]),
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


def create_backup(settings: Settings, *, scheduled: bool = False) -> dict[str, Any]:
    """Copy the database and all media, then prune. Returns what the console shows about it."""
    made = _create(settings, "backup", with_media=True, scheduled=scheduled)
    try:
        prune()
    except Exception:
        # The backup is whole; the next one prunes again.
        LOGGER.warning("old backups could not be removed", exc_info=True)
    return made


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
        if read_manifest(backup_folder() / item["name"]).get("update") == update:
            return str(item["name"])
    made = _create(settings, "before-update", with_media=False, update=update)
    return str(made["name"])


def _kind(name: str, manifest: dict[str, Any]) -> str:
    if name.startswith("studio-before-"):
        return "before_update" if name.startswith("studio-before-update-") else "before_restore"
    return "scheduled" if manifest.get("scheduled") else "manual"


def _summary(name: str, manifest: dict[str, Any]) -> dict[str, Any]:
    tables = manifest["database"]["tables"]
    media = manifest["media"]
    size = sum(int(item["bytes"]) for item in [*tables, *media])
    return {
        "name": name,
        "kind": _kind(name, manifest),
        "created_at": manifest["created_at"],
        "with_media": bool(manifest["with_media"]),
        "productions": next((t["rows"] for t in tables if t["table"] == "productions"), 0),
        "media_files": len(media),
        "bytes": size,
        # What it took on the disk: less than its size when the pool had most of it.
        "added_bytes": int(manifest.get("added_bytes", size)),
    }


def read_manifest(folder: Path) -> dict[str, Any]:
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        if manifest["format"] not in {WHOLE_FOLDER, FORMAT}:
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
            found.append(_summary(folder.name, read_manifest(folder)))
        except BackupError:
            LOGGER.warning("backup %s can't be read", folder.name, exc_info=True)
    return sorted(found, key=lambda item: str(item["created_at"]), reverse=True)


def _by_day_and_week(backups: Sequence[tuple[str, datetime]], daily: int, weekly: int) -> set[str]:
    """The newest backup of each of the last ``daily`` days that have one, and of each of the
    ``weekly`` weeks before those. Counted in backups, not in time: a PC that was off for a
    month keeps what it has."""
    days: dict[Any, str] = {}
    weeks: dict[Any, str] = {}
    for name, at in sorted(backups, key=lambda item: item[1], reverse=True):
        days.setdefault(at.date(), name)
        weeks.setdefault(at.isocalendar()[:2], name)
    recent = list(days.values())[:daily]
    return {*recent, *[name for name in weeks.values() if name not in recent][:weekly]}


def _to_keep(backups: Sequence[dict[str, Any]], now: datetime) -> set[str]:
    """Which backups stay: each kind has its own rule."""
    at = {b["name"]: datetime.fromisoformat(b["created_at"]).astimezone(UTC) for b in backups}
    names = {
        kind: [b["name"] for b in backups if b["kind"] == kind]  # newest first
        for kind in ("scheduled", "manual", "before_update", "before_restore")
    }
    keep = set(names["manual"])
    keep |= _by_day_and_week([(n, at[n]) for n in names["scheduled"]], KEEP_DAILY, KEEP_WEEKLY)
    for kind in ("before_update", "before_restore"):
        keep |= set(names[kind][:KEEP_BEFORE])
        keep |= {n for n in names[kind] if at[n] > now - timedelta(days=KEEP_BEFORE_DAYS)}
    return keep


def prune(*, now: datetime | None = None) -> dict[str, int]:
    """Remove the backups that are no longer kept, then the media that no backup names.

    Safe to break off anywhere: a backup first loses its name, so that it no longer counts as
    one, and a pool file goes only after every manifest that is left was read. If one of them
    can't be read, the pool stays as it is.
    """
    now = now or datetime.now(UTC)
    root = backup_folder()
    backups = list_backups()
    keep = _to_keep(backups, now)
    removed = 0
    for item in backups:
        if item["name"] in keep:
            continue
        go_on()
        going = root / f"{item['name']}.partial"
        try:
            (root / item["name"]).rename(going)
        except OSError:
            LOGGER.warning("old backup %s can't be removed now", item["name"], exc_info=True)
            continue
        shutil.rmtree(going, ignore_errors=True)
        removed += 1
    files = _prune_pool(root, now)
    if removed or files:
        LOGGER.info("removed %d old backups and %d media files nobody needs", removed, files)
    return {"backups": removed, "files": files}


def _prune_pool(root: Path, now: datetime) -> int:
    pool = root / POOL
    if not pool.is_dir():
        return 0
    needed: set[str] = set()
    for folder in root.iterdir():
        if not _NAME.fullmatch(folder.name):
            continue
        try:
            manifest = read_manifest(folder)
        except BackupError:
            LOGGER.warning("no media is removed while backup %s can't be read", folder.name)
            return 0
        if manifest["format"] == FORMAT:
            needed |= {str(item["sha256"]) for item in manifest["media"]}
    removed = 0
    before = (now - _ORPHAN_AGE).timestamp()
    for path in pool.glob("??/*"):
        go_on()
        if path.name not in needed and path.stat().st_mtime < before:
            path.unlink(missing_ok=True)
            removed += 1
    return removed


def check_files(
    folder: Path, manifest: dict[str, Any], media: Sequence[dict[str, Any]] | None = None
) -> None:
    """Compare the files with the manifest: all of them, or the database and some ``media``."""
    files = [
        (folder, folder / "database" / f"{item['table']}.copy", item)
        for item in manifest["database"]["tables"]
    ]
    home = folder if manifest["format"] == WHOLE_FOLDER else folder.parent / POOL
    listed = manifest["media"] if media is None else media
    files += [(home, media_file(folder, manifest, item), item) for item in listed]
    for base, path, item in files:
        go_on()
        inside = path.resolve().is_relative_to(base.resolve())
        if not inside or not is_right(path, item["sha256"]):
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
    manifest = read_manifest(folder)
    check_files(folder, manifest)
    with db_connect(settings) as conn, conn.cursor() as cur:
        _check_fits(cur, manifest["database"])
    before = _create(settings, "before-restore", with_media=False)
    added = _load_media(settings, folder, manifest)
    load_database(settings, folder / "database", manifest["database"])
    LOGGER.info("backup %s restored: %d media files put back", name, added)
    return {**_summary(name, manifest), "media_added": added, "saved_before": before["name"]}

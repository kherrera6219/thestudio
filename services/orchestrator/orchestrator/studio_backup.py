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
import re
import shutil
import time
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

from shared_runtime import config
from shared_runtime.atomic_io import atomic_write_json

from . import backup_database, backup_files, object_store
from .settings import Settings
from .storage_core import db_connect

LOGGER = logging.getLogger(__name__)

FORMAT: Final[int] = 2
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
_SPARE_BYTES: Final[int] = 200_000_000


def backup_folder() -> Path:
    return Path(config.text("STUDIO_BACKUP_DIR") or DEFAULT_FOLDER)


def shown_folder() -> str:
    """Where the backups are on the PC, for the console."""
    host = config.text("STUDIO_OUTPUT_HOST_ROOT")
    if not host or config.text("STUDIO_BACKUP_DIR"):
        return str(backup_folder())
    return f"{host.rstrip('/').rstrip(chr(92))}{chr(92) if chr(92) in host else '/'}backups"


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------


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
        raise backup_files.BackupError(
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
        if known and not backup_files.is_whole(
            backup_files.pool_file(root, known["sha256"]), stored.size
        ):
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
        backup_files.go_on()
        if known is not None:
            media.append(known)
            continue
        opened = object_store.open_object(settings, stored.key)
        if opened is None:
            continue  # deleted since the list was made
        pool = root / backup_files.POOL
        pool.mkdir(exist_ok=True)
        # One backup runs at a time, so one name is enough; a crash leaves at most this file.
        fresh = pool / "incoming.partial"
        digest = hashlib.sha256()
        try:
            with fresh.open("wb") as out:
                for block in opened.chunks:
                    out.write(block)
                    digest.update(block)
                backup_files.to_disk(out)
        except BaseException:
            fresh.unlink(missing_ok=True)
            raise
        size = fresh.stat().st_size
        place = backup_files.pool_file(root, digest.hexdigest())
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
        raise backup_files.BackupError("this backup holds media, and object storage is turned off")
    object_store.ensure_bucket(settings)
    have = dict(object_store.list_objects(settings))
    added = 0
    for item in media:
        if have.get(item["key"]) == item["bytes"]:
            continue
        object_store.put_file(
            settings,
            item["key"],
            str(backup_files.media_file(folder, manifest, item)),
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
        raise backup_files.BackupError(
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
        database = backup_database.dump_database(settings, partial / "database")
        media, added = _copy_media(settings, root, plan)
        manifest = {
            "format": FORMAT if with_media else backup_files.WHOLE_FOLDER,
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
        raise backup_files.BackupError(
            f"the backup could not be written: {exc.strerror or exc}"
        ) from exc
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
        for table in backup_database.list_tables(cur):
            # xmin is the transaction that wrote the row.
            cur.execute(
                f"SELECT count(*), sum(xmin::text::bigint) FROM {backup_database.identifier(table)}"  # nosec B608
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
    set_by_hand = config.text("STUDIO_BACKUP_DIR")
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
        if manifest["format"] not in {backup_files.WHOLE_FOLDER, FORMAT}:
            raise backup_files.BackupError(
                "this backup was made in a format this version can't read"
            )
        _summary(folder.name, manifest)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise backup_files.BackupError("this backup's manifest is missing or damaged") from exc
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
        except backup_files.BackupError:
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
        backup_files.go_on()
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
    pool = root / backup_files.POOL
    if not pool.is_dir():
        return 0
    needed: set[str] = set()
    for folder in root.iterdir():
        if not _NAME.fullmatch(folder.name):
            continue
        try:
            manifest = read_manifest(folder)
        except backup_files.BackupError:
            LOGGER.warning("no media is removed while backup %s can't be read", folder.name)
            return 0
        if manifest["format"] == FORMAT:
            needed |= {str(item["sha256"]) for item in manifest["media"]}
    removed = 0
    before = (now - _ORPHAN_AGE).timestamp()
    for path in pool.glob("??/*"):
        backup_files.go_on()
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
    home = (
        folder
        if manifest["format"] == backup_files.WHOLE_FOLDER
        else folder.parent / backup_files.POOL
    )
    listed = manifest["media"] if media is None else media
    files += [(home, backup_files.media_file(folder, manifest, item), item) for item in listed]
    for base, path, item in files:
        backup_files.go_on()
        inside = path.resolve().is_relative_to(base.resolve())
        if not inside or not backup_files.is_right(path, item["sha256"]):
            raise backup_files.BackupError(
                f"this backup is damaged ({path.parent.name}/{path.name}); nothing was changed"
            )


def restore_backup(settings: Settings, name: str) -> dict[str, Any]:
    """Bring the studio back to a backup. The state before it is kept as another backup."""
    if not _NAME.fullmatch(name):
        raise backup_files.BackupError("there is no backup with that name")
    folder = backup_folder() / name
    if not folder.is_dir():
        raise backup_files.BackupError("there is no backup with that name")
    manifest = read_manifest(folder)
    check_files(folder, manifest)
    with db_connect(settings) as conn, conn.cursor() as cur:
        backup_database.check_fits(cur, manifest["database"])
    before = _create(settings, "before-restore", with_media=False)
    added = _load_media(settings, folder, manifest)
    backup_database.load_database(settings, folder / "database", manifest["database"])
    LOGGER.info("backup %s restored: %d media files put back", name, added)
    return {**_summary(name, manifest), "media_added": added, "saved_before": before["name"]}

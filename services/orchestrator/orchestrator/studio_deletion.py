"""studio_deletion.py: the trash, and removing productions for good (V026).

Deleting a production puts it in the trash: it is out of every list and nothing can work on
it, and it comes back unchanged. After ``STUDIO_TRASH_DAYS`` days, or when a person says so,
it is removed for good:

1. In one transaction the rows go and a tombstone (``studio_deleted_productions``) stays. From
   then on no other production can start to use its files (``studio_files``).
2. Then its files go, except those that another production uses. The tombstone stays open
   until none is left, so a removal that is killed at any point is finished by the next
   ``purge_expired``. Files that the last user of an earlier deleted production leaves behind
   go the same way.

Spending and the activity log stay. A restored backup does not bring a removed production
back (``after_restore``). Lock order: jobs, spend, rows, files, and the activity log last.
"""

from __future__ import annotations

import logging
import math
import os
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, Final

import psycopg

from . import idempotency, object_store, storage_audit, storage_jobs, storage_spend, studio_files
from . import storage_productions as sp
from .settings import Settings
from .storage_core import _to_iso, get_connection
from .studio import production_records as pr

LOGGER = logging.getLogger(__name__)

TRASH_DAYS_ENV: Final[str] = "STUDIO_TRASH_DAYS"
DEFAULT_TRASH_DAYS: Final[int] = 30
MAX_TRASH_DAYS: Final[int] = 3650
# What one call of ``purge_expired`` does at most, so that it never runs for long.
PURGE_PRODUCTIONS: Final[int] = 5
PURGE_FILES: Final[int] = 500
PURGE_TOMBSTONES: Final[int] = 50

_warned = False


def trash_days() -> int | None:
    """How long the trash keeps a production; None when the setting can't be used.

    Then nothing is removed by itself: a typing mistake must not delete a film early.
    """
    global _warned
    raw = os.getenv(TRASH_DAYS_ENV, "").strip()
    if not raw:
        return DEFAULT_TRASH_DAYS
    if raw.isascii() and raw.isdigit() and 1 <= int(raw) <= MAX_TRASH_DAYS:
        return int(raw)
    if not _warned:
        _warned = True
        LOGGER.warning(
            "%s must be a whole number of days from 1 to %d; until it is, nothing in the trash "
            "is removed by itself",
            TRASH_DAYS_ENV,
            MAX_TRASH_DAYS,
        )
    return None


# ---------------------------------------------------------------------------
# The trash
# ---------------------------------------------------------------------------


def _row(cur: Any, production_id: str) -> tuple[str, datetime | None]:
    """Title and time in the trash of a production, with its row locked."""
    cur.execute(
        "SELECT title, deleted_at FROM productions WHERE production_id = %s FOR UPDATE",
        (production_id,),
    )
    row = cur.fetchone()
    if row is None:
        raise LookupError("production not found")
    return str(row[0]), row[1]


def _refuse_while_busy(cur: Any, production_id: str) -> None:
    """Raise when work on the production runs, or an order for it is still out."""
    cur.execute(
        "SELECT kind, step FROM studio_jobs WHERE status = 'running' AND production_id = %s",
        (production_id,),
    )
    if row := cur.fetchone():
        doing = f" ({row[1]})" if row[1] else ""
        raise storage_jobs.JobBusy(
            f"the studio is still working on this production{doing}; stop it first, then delete it"
        )
    storage_spend.lock_spend(cur)
    cur.execute(
        "SELECT 1 FROM studio_spend_reservations "
        "WHERE production_id = %s AND status = 'reserved' LIMIT 1",
        (production_id,),
    )
    if cur.fetchone():
        raise storage_jobs.JobBusy(
            "an AI model is still answering for this production; wait until it is done "
            "(at most 30 minutes), then delete it"
        )


def move_to_trash(settings: Settings, production_id: str) -> dict[str, Any]:
    """Put a production in the trash. Again changes nothing. Raises ``JobBusy``."""
    try:
        with get_connection() as conn, conn.cursor() as cur:
            storage_jobs.lock_jobs(cur)
            _refuse_while_busy(cur, production_id)
            title, deleted_at = _row(cur, production_id)
            if deleted_at is None:
                cur.execute(
                    """
                    UPDATE productions SET deleted_at = clock_timestamp(), deleted_by = %s
                    WHERE production_id = %s RETURNING deleted_at
                    """,
                    (storage_audit.acting_as(), production_id),
                )
                deleted_at = cur.fetchone()[0]
                storage_audit.append(
                    cur, "production_trashed", production_id=production_id, detail={"title": title}
                )
    except psycopg.errors.LockNotAvailable as exc:
        raise storage_jobs.JobBusy(storage_jobs.RESTORING) from exc
    return {"production_id": production_id, "title": title, **kept_until(deleted_at)}


def take_back(settings: Settings, production_id: str) -> dict[str, Any]:
    """Take a production out of the trash, as it was. One that is not in it stays as it is."""
    with get_connection() as conn, conn.cursor() as cur:
        title, deleted_at = _row(cur, production_id)
        if deleted_at is not None:
            cur.execute(
                "UPDATE productions SET deleted_at = NULL, deleted_by = NULL "
                "WHERE production_id = %s",
                (production_id,),
            )
            storage_audit.append(
                cur, "production_untrashed", production_id=production_id, detail={"title": title}
            )
    found = sp.get_production(settings, production_id)
    if found is None:
        raise LookupError("production not found")
    return found


def kept_until(deleted_at: datetime | str) -> dict[str, Any]:
    """When a production in the trash is removed; no date while the setting has a mistake."""
    at = deleted_at if isinstance(deleted_at, datetime) else datetime.fromisoformat(deleted_at)
    days = trash_days()
    if days is None:
        return {"deleted_at": _to_iso(at), "removed_after": None, "days_left": None}
    end = at + timedelta(days=days)
    left = (end - datetime.now(at.tzinfo)).total_seconds() / 86_400
    return {
        "deleted_at": _to_iso(at),
        "removed_after": _to_iso(end),
        "days_left": max(0, math.ceil(left)),
    }


def why_gone(settings: Settings, production_id: str) -> str | None:
    """Why a production can't be opened: it is in the trash, or was deleted for good."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT 'trash' FROM productions WHERE production_id = %s AND deleted_at IS NOT NULL
            UNION ALL
            SELECT 'deleted' FROM studio_deleted_productions WHERE production_id = %s
            LIMIT 1
            """,
            (production_id, production_id),
        )
        row = cur.fetchone()
    if row is None:
        return None
    if row[0] == "trash":
        return "This production is in the trash. Put it back first: Productions, Trash, Undo."
    return "This production was deleted for good."


# ---------------------------------------------------------------------------
# Removing for good
# ---------------------------------------------------------------------------


def _remove_rows(cur: Any, production_id: str) -> None:
    """Delete a production's rows and leave the tombstone. The caller holds its row."""
    studio_files.lock_all(cur)
    cur.execute(
        "SELECT DISTINCT uri FROM production_assets WHERE production_id = %s", (production_id,)
    )
    # Other productions' files it used. If their owner is gone too, someone must look again
    # whether anybody still uses them.
    owners = {studio_files.owner_of(row[0]) for row in cur.fetchall()} - {"", production_id}
    cur.execute(
        "UPDATE studio_deleted_productions SET files_done_at = NULL WHERE production_id = ANY(%s)",
        (sorted(owners),),
    )
    cur.execute(
        """
        INSERT INTO studio_deleted_productions (production_id) VALUES (%s)
        ON CONFLICT (production_id) DO UPDATE SET files_done_at = NULL
        """,
        (production_id,),
    )
    idempotency.forget_production(cur, production_id)
    # Scenes, shots, takes, assets and jobs go along; the spend record stays (V020).
    cur.execute("DELETE FROM productions WHERE production_id = %s", (production_id,))


def delete_for_good(settings: Settings, production_id: str) -> dict[str, Any]:
    """Remove a production from the trash for good; its files follow (``clear_files``)."""
    with get_connection() as conn, conn.cursor() as cur:
        try:
            title, deleted_at = _row(cur, production_id)
        except LookupError:
            cur.execute(
                "SELECT 1 FROM studio_deleted_productions WHERE production_id = %s",
                (production_id,),
            )
            if cur.fetchone() is None:
                raise
            return {"production_id": production_id, "deleted": True}
        if deleted_at is None:
            raise pr.ProductionError("only a production in the trash can be deleted for good")
        _remove_rows(cur, production_id)
        storage_audit.append(
            cur, "production_deleted", production_id=production_id, detail={"title": title}
        )
    return {"production_id": production_id, "deleted": True}


def _remove_expired(settings: Settings, days: int) -> int:
    removed = 0
    while removed < PURGE_PRODUCTIONS:
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT production_id, title FROM productions
                WHERE deleted_at < clock_timestamp() - make_interval(days => %s)
                ORDER BY deleted_at LIMIT 1 FOR UPDATE SKIP LOCKED
                """,
                (days,),
            )
            row = cur.fetchone()
            if row is None:
                return removed
            _remove_rows(cur, row[0])
            storage_audit.append(
                cur,
                "production_deleted",
                production_id=row[0],
                detail={"title": row[1], "after_days": days},
            )
        removed += 1
    return removed


def _maintenance() -> str:
    """The backup or restore that runs now, or nothing. Emptying the trash is itself upkeep."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT kind FROM studio_jobs WHERE status = 'running' AND production_id IS NULL "
            "AND kind <> %s AND lease_until > clock_timestamp() LIMIT 1",
            (storage_jobs.UPKEEP,),
        )
        row = cur.fetchone()
    return str(row[0]) if row else ""


def _still_used(cur: Any, production_id: str) -> set[str]:
    """The keys of a deleted production's files that other productions use."""
    # By key: the bucket's name can change when the store is moved.
    cur.execute(
        "SELECT uri FROM production_assets WHERE position(%s in uri) > 0",
        (f"/{studio_files.ROOT}{production_id}/",),
    )
    return {studio_files.key_of(row[0]) for row in cur.fetchall()}


def _close(production_id: str, kept: set[str], deleted: int) -> bool:
    """Close the tombstone, unless one of the kept files lost its last user meanwhile."""
    with get_connection() as conn, conn.cursor() as cur:
        studio_files.lock_all(cur)
        if kept - _still_used(cur, production_id):
            return False
        cur.execute(
            "UPDATE studio_deleted_productions SET files_done_at = clock_timestamp() "
            "WHERE production_id = %s AND files_done_at IS NULL",
            (production_id,),
        )
        if cur.rowcount == 1 and deleted:
            storage_audit.append(
                cur,
                "production_files_deleted",
                production_id=production_id,
                detail={"files": deleted, "kept": len(kept)},
            )
    return True


def clear_files(settings: Settings, production_id: str, limit: int = PURGE_FILES) -> dict[str, Any]:
    """Delete up to ``limit`` files of a removed production, and close its tombstone at the end.

    Can be stopped and repeated at any point, also by two processes at once. Waits while a
    backup or a restore runs: it reads or writes the same files.
    """
    if not settings.object_storage_enabled or _maintenance():
        return {"files": 0, "done": False}
    stored = object_store.list_prefix(settings, f"{studio_files.ROOT}{production_id}/")
    kept: set[str] = set()
    if stored:
        with get_connection() as conn, conn.cursor() as cur:
            kept = _still_used(cur, production_id) & {key for key, _size in stored}
    waiting = [key for key, _size in stored if key not in kept]
    for key in waiting[:limit]:
        object_store.delete_object(settings, key)
    deleted = min(len(waiting), limit)
    done = len(waiting) <= limit and _close(production_id, kept, deleted)
    return {"files": deleted, "done": done}


def clear_all_files(settings: Settings, production_id: str) -> None:
    """After "Delete for good": all files, in steps. What fails is left to ``purge_expired``."""
    try:
        while (step := clear_files(settings, production_id))["files"] and not step["done"]:
            pass
    except Exception as exc:
        LOGGER.warning(
            "the files of %s are not all deleted yet (%s); this is tried again",
            production_id,
            type(exc).__name__,
        )


def purge_expired(settings: Settings) -> dict[str, Any]:
    """One step of emptying the trash: call it again and again, for example every hour.

    Removes productions whose time in the trash is over and deletes files that are still
    waiting. Does a limited amount; ``more`` says that there is more to do now. Safe to kill,
    and safe to run twice at once.
    """
    report: dict[str, Any] = {"productions": 0, "files": 0, "failed": 0, "more": False}
    if _maintenance() == storage_jobs.RESTORE:
        return report
    days = trash_days()
    if days is not None:
        report["productions"] = _remove_expired(settings, days)
        report["more"] = report["productions"] == PURGE_PRODUCTIONS
    if not settings.object_storage_enabled:
        return report
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT production_id FROM studio_deleted_productions WHERE files_done_at IS NULL "
            "ORDER BY random() LIMIT %s",  # one that keeps failing must not hold up the rest
            (PURGE_TOMBSTONES + 1,),
        )
        waiting = [str(row[0]) for row in cur.fetchall()]
    report["more"] = report["more"] or len(waiting) > PURGE_TOMBSTONES
    for production_id in waiting[:PURGE_TOMBSTONES]:
        left = PURGE_FILES - report["files"]
        if left <= 0:
            report["more"] = True
            break
        try:
            step = clear_files(settings, production_id, left)
        except Exception as exc:
            LOGGER.warning("could not delete files of %s: %s", production_id, type(exc).__name__)
            report["failed"] += 1
            continue
        report["files"] += step["files"]
        report["more"] = report["more"] or (not step["done"] and step["files"] > 0)
    return report


# ---------------------------------------------------------------------------
# Restoring a backup
# ---------------------------------------------------------------------------


def before_restore(cur: Any) -> None:
    """Set the current tombstones aside before a restore replaces every row."""
    cur.execute(
        "CREATE TEMP TABLE kept_deleted ON COMMIT DROP AS SELECT * FROM studio_deleted_productions"
    )


def after_restore(cur: Any) -> Sequence[str]:
    """In a restore's transaction: what was deleted for good stays deleted.

    The current tombstones are added to the backup's, and productions that have one are
    removed again. The restore may have put their files back, so every tombstone is looked at
    again. Returns the ids that were removed.
    """
    cur.execute(
        """
        INSERT INTO studio_deleted_productions SELECT * FROM kept_deleted
        ON CONFLICT (production_id) DO NOTHING
        """
    )
    cur.execute("UPDATE studio_deleted_productions SET files_done_at = NULL")
    # A production that comes back in the trash gets its whole time there: it may be the one
    # this backup was restored for.
    cur.execute(
        "UPDATE productions SET deleted_at = clock_timestamp() WHERE deleted_at IS NOT NULL"
    )
    cur.execute(
        "SELECT p.production_id, p.title FROM productions p "
        "JOIN studio_deleted_productions d USING (production_id) ORDER BY p.production_id"
    )
    found = [(str(row[0]), str(row[1])) for row in cur.fetchall()]
    # The restore loads rows with triggers off; here they must take the scenes, shots and
    # files along and keep the spend record.
    cur.execute("SET LOCAL session_replication_role = origin")
    for production_id, _title in found:
        _remove_rows(cur, production_id)
    cur.execute("SET LOCAL session_replication_role = replica")
    for production_id, title in found:
        storage_audit.append(
            cur,
            "production_deleted",
            production_id=production_id,
            detail={"title": title, "came_with_backup": True},
        )
    return [production_id for production_id, _title in found]

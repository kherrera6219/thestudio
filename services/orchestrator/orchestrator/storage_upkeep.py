"""storage_upkeep.py: when the studio's upkeep ran, and what a person chose about it (V027).

``take`` runs inside ``storage_jobs.claim``: under its lock, one process gets a due task and
every other one finds it not due any more. It notes the run as failed right away, so a run
that never says how it ended (a crash, a power cut) shows, and is tried again later.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any, Final

from . import storage_audit
from .settings import Settings
from .storage_core import _json_to_dict, _to_iso, get_connection

BROKE_OFF: Final[str] = "it was cut short: theStudio stopped, or the PC went off"
MEDIA_CLEANUP: Final[str] = "media_cleanup"
DEFAULT_CLEANUP_DAYS: Final[int] = 30
MAX_CLEANUP_DAYS: Final[int] = 3650
# After a failure: 30 minutes, then twice as long each time, up to 6 hours.
_FIRST_RETRY_MIN: Final[int] = 30
_LONGEST_RETRY_MIN: Final[int] = 360

_COLUMNS: Final[str] = """task, enabled, options_json, last_started_at, last_ok_at, last_error,
    failed_at, failures, next_try_at, result_json"""


def _row(row: Any) -> dict[str, Any]:
    return {
        "task": row[0],
        "enabled": row[1],
        "options": _json_to_dict(row[2]),
        "last_started_at": _to_iso(row[3]) if row[3] else None,
        "last_ok_at": _to_iso(row[4]) if row[4] else None,
        "error": row[5],
        "failed_at": _to_iso(row[6]) if row[6] else None,
        "failures": int(row[7]),
        "next_run_at": _to_iso(row[8]) if row[8] else None,
        "result": _json_to_dict(row[9]) if row[9] is not None else None,
    }


def load(settings: Settings) -> dict[str, dict[str, Any]]:
    """What is known about each task that ever ran, or that a person set."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(f"SELECT {_COLUMNS} FROM studio_upkeep")  # nosec B608
        return {row[0]: _row(row) for row in cur.fetchall()}


def due(settings: Settings, task: str) -> bool:
    """Whether a task may run now. It is asked again, under a lock, by ``take``."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM studio_upkeep WHERE task = %s AND next_try_at > clock_timestamp()",
            (task,),
        )
        return cur.fetchone() is None


def take(cur: Any, task: str, *, anyway: bool = False) -> bool:
    """Take a task for one run. False when it is not due; ``anyway``: a person asked for it."""
    cur.execute(
        """
        INSERT INTO studio_upkeep AS u
            (task, last_started_at, failures, failed_at, last_error, next_try_at)
        VALUES (%(task)s, clock_timestamp(), 1, clock_timestamp(), %(error)s,
                clock_timestamp() + make_interval(mins => %(first)s))
        ON CONFLICT (task) DO UPDATE SET
            last_started_at = clock_timestamp(),
            failures = u.failures + 1,
            failed_at = clock_timestamp(),
            last_error = %(error)s,
            next_try_at = clock_timestamp() + make_interval(
                mins => LEAST(%(first)s * 2 ^ LEAST(u.failures, 10), %(longest)s)::int
            )
        WHERE %(anyway)s OR u.next_try_at IS NULL OR u.next_try_at <= clock_timestamp()
        """,
        {
            "task": task,
            "error": BROKE_OFF,
            "first": _FIRST_RETRY_MIN,
            "longest": _LONGEST_RETRY_MIN,
            "anyway": anyway,
        },
    )
    return bool(cur.rowcount == 1)


def done(settings: Settings, task: str, every: timedelta, result: dict[str, Any] | None) -> None:
    """A run worked. The next one is counted from its start, so it does not creep later."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE studio_upkeep SET last_ok_at = clock_timestamp(), last_error = NULL,
                failed_at = NULL, failures = 0, result_json = %s::jsonb,
                next_try_at = last_started_at + %s
            WHERE task = %s
            """,
            (json.dumps(result or {}, default=str), every, task),
        )


def failed(settings: Settings, task: str, error: str) -> None:
    """A run failed. ``take`` has set when it is tried again."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE studio_upkeep SET last_error = %s, failed_at = clock_timestamp() "
            "WHERE task = %s",
            (error[:500], task),
        )


def forgive(settings: Settings, task: str) -> None:
    """A person did it by hand, and it worked: what went wrong before is over."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE studio_upkeep SET last_error = NULL, failed_at = NULL, failures = 0 "
            "WHERE task = %s",
            (task,),
        )


def cleanup_choice(known: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Whether finished films are cleaned up, and after how many days. Off until chosen."""
    row = known.get(MEDIA_CLEANUP) or {}
    days = (row.get("options") or {}).get("days", DEFAULT_CLEANUP_DAYS)
    return {"enabled": bool(row.get("enabled")), "days": int(days)}


def choose_cleanup(
    settings: Settings, *, enabled: bool, days: int, first_after: timedelta
) -> dict[str, Any]:
    """Save the choice, with its entry in the activity log. Switching it on deletes nothing
    before ``first_after``, so there is time to think again."""
    if not 1 <= days <= MAX_CLEANUP_DAYS:
        raise ValueError(f"days must be from 1 to {MAX_CLEANUP_DAYS}")
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO studio_upkeep (task) VALUES (%s) ON CONFLICT (task) DO NOTHING",
            (MEDIA_CLEANUP,),
        )
        cur.execute(
            f"SELECT {_COLUMNS} FROM studio_upkeep WHERE task = %s FOR UPDATE",  # nosec B608
            (MEDIA_CLEANUP,),
        )
        was = cleanup_choice({MEDIA_CLEANUP: _row(cur.fetchone())})
        now = {"enabled": enabled, "days": days}
        if now != was:
            cur.execute(
                """
                UPDATE studio_upkeep SET enabled = %s, options_json = %s::jsonb,
                    last_error = NULL, failed_at = NULL, failures = 0,
                    next_try_at = clock_timestamp() + %s
                WHERE task = %s
                """,
                (enabled, json.dumps({"days": days}), first_after, MEDIA_CLEANUP),
            )
            storage_audit.append(cur, "media_cleanup_set", detail={**now, "before": was})
    return now

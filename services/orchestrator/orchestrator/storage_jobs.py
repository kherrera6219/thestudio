"""storage_jobs.py: the studio's running work, in the database (V022).

One row per job: a shoot, a render, a script, a backup. A process holds a job by renewing
its lease. When it dies the lease runs out, and ``recover_expired`` closes the job as
``interrupted``: the money it had open is counted, and the shots it left half made go back
to where carrying on films only what is missing. Nothing starts again by itself.

Rules, the same with one process or several on one database:

- one running job per production;
- one backup or restore at a time;
- a restore and work on any production never run together (a backup may).

Locks are always taken in this order: ``_LOCK_KEY``, ``storage_spend``'s lock, then rows.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any, Final

import psycopg

from shared_runtime import reference
from shared_runtime.audit_identity import SYSTEM

from . import storage_audit, storage_spend
from .job_fence import Job, lease_s
from .settings import Settings
from .storage_core import _json_to_dict, _json_to_list, _to_iso, get_connection
from .studio import production_records as pr

_LOCK_KEY: Final[int] = 0x57D10_10B5  # "studio jobs"
# A restore holds every table while it replaces the rows; a claim does not wait for that.
_CLAIM_WAIT: Final[str] = "10s"

# The runs a person can carry on with.
RUN_KINDS: Final[tuple[str, ...]] = ("shoot", "qc", "pipeline", "render")
RESTORE: Final[str] = "restore"
# Work on the whole studio, and what a person who has to wait is told about it.
MAINTENANCE_NAMES: Final[dict[str, str]] = {
    "restore_test": "restore test",
    "upkeep": "short clean-up",
    "benchmark": "benchmark of the writing models",
}
# The benchmark holds the whole studio, so that a restore can't replace what it counts.
BENCHMARK: Final[str] = "benchmark"
# One request's work, such as a turn with the Producer. Its result is on the production; when
# it breaks off, ``step_problem`` says so to whoever looks at the production next.
STEP_KINDS: Final[tuple[str, ...]] = (
    "producer",
    "rights",
    "script",
    "storyboard",
    "notes",
    "generate",
)
UPKEEP: Final[str] = "upkeep"
# These write in the activity log themselves: what is deleted, and what is asked for.
_LOG_THEMSELVES: Final[frozenset[str]] = frozenset({UPKEEP, BENCHMARK})
GONE: Final[str] = "theStudio stopped unexpectedly"
RESTORING: Final[str] = "a backup is being restored; wait for it"

_COLUMNS: Final[str] = """job_id, production_id, kind, status, owner, step, roles_json,
    stop_requested_at, result_json, error, started_at, finished_at,
    stop_now, stop_requested_by, stop_open_orders, request_json, request_id"""


class JobBusy(pr.ProductionError):
    """Another job is in the way; the text says which."""

    api_code = "production_busy"


class NotNeeded(RuntimeError):
    """What the job was for is not due any more: another process has done it."""


def _row(row: Any) -> dict[str, Any]:
    return {
        "job_id": row[0],
        "production_id": row[1],
        "kind": row[2],
        "status": row[3],
        "owner": row[4],
        "step": row[5],
        "roles": _json_to_list(row[6]),
        "stop_requested_at": _to_iso(row[7]) if row[7] else None,
        "result": _json_to_dict(row[8]) if row[8] is not None else None,
        "error": row[9],
        "started_at": _to_iso(row[10]),
        "finished_at": _to_iso(row[11]) if row[11] else None,
        "stop_now": bool(row[12]),
        "stop_requested_by": row[13],
        "stop_open_orders": row[14],
        "request": _json_to_dict(row[15]),
        # The reference number of the request that started it; older jobs have none.
        "request_id": row[16],
    }


# ---------------------------------------------------------------------------
# Holding a job
# ---------------------------------------------------------------------------


def lock_jobs(cur: Any) -> None:
    """No job starts or ends until the caller's transaction does."""
    cur.execute(f"SET LOCAL lock_timeout = '{_CLAIM_WAIT}'")
    cur.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
    # A job whose process is gone is not in the way.
    _recover(cur)


def claim(
    settings: Settings,
    production_id: str | None,
    kind: str,
    *,
    owner: str,
    request: dict[str, Any] | None = None,
    only_if: Callable[[Any], bool] | None = None,
) -> Job:
    """Start a job, or raise ``JobBusy``. No production means work on the whole studio.

    ``request`` is what was asked for; never put keys in it. ``only_if`` gets the cursor of
    the same transaction; when it says no, nothing is started and ``NotNeeded`` is raised.
    The job keeps the reference number of the request, or gets one of its own.
    """
    request_id = reference.of_job()
    try:
        with reference.using(request_id), get_connection() as conn, conn.cursor() as cur:
            lock_jobs(cur)
            _check_free(cur, production_id, kind)
            if only_if is not None and not only_if(cur):
                raise NotNeeded(kind)
            cur.execute(
                """
                INSERT INTO studio_jobs
                    (job_id, production_id, kind, owner, lease_until, request_json, request_id)
                VALUES (%s, %s, %s, %s, clock_timestamp() + make_interval(secs => %s), %s::jsonb,
                        %s)
                RETURNING token
                """,
                (
                    job_id := pr.new_id("job"),
                    production_id,
                    kind,
                    owner,
                    lease_s(),
                    json.dumps(request or {}),
                    request_id,
                ),
            )
            token = int(cur.fetchone()[0])
            _log_start(cur, production_id, kind)
    except psycopg.errors.ForeignKeyViolation as exc:
        raise LookupError("production not found") from exc
    except psycopg.errors.LockNotAvailable as exc:
        raise JobBusy(RESTORING) from exc
    return Job(
        job_id=job_id,
        token=token,
        kind=kind,
        production_id=production_id,
        request_id=request_id,
    )


# Jobs that spend money. A change plan is logged when it is agreed to (``storage_changes``).
_SPENDING_KINDS: Final[tuple[str, ...]] = ("pipeline", "shoot", "qc", "script", "storyboard")


def _log_start(cur: Any, production_id: str | None, kind: str) -> None:
    """The activity log's entry for a job a person started, before any of it happens."""
    if production_id is None:
        if kind not in _LOG_THEMSELVES:
            storage_audit.append(cur, f"{kind}_started")
        return
    if kind not in _SPENDING_KINDS:
        return
    cur.execute(
        "SELECT title, status, cost_estimate_usd, cost_cap_usd, cost_actual_usd "
        "FROM productions WHERE production_id = %s",
        (production_id,),
    )
    title, status, estimate, cap, spent = cur.fetchone()
    storage_audit.append(
        cur,
        "work_started",
        production_id=production_id,
        detail={
            "title": title,
            "work": kind,
            "carry_on": status == "in_production",
            "estimate_usd": None if estimate is None else float(estimate),
            "cap_usd": None if cap is None else float(cap),
            "spent_usd": float(spent or 0),
        },
    )


def _log_end(
    cur: Any, kind: str, status: str, error: str | None, result: dict[str, Any] | None
) -> None:
    """How a backup or a restore ended. A restore that worked has said so (``restored``)."""
    if kind in _LOG_THEMSELVES or (kind == RESTORE and status == "finished"):
        return
    made = result or {}
    detail: dict[str, Any] = {
        key: made[key] for key in ("name", "bytes", "media_checked") if key in made
    }
    if error:
        detail["error"] = error[:300]
    storage_audit.append(cur, f"{kind}_{status}", detail=detail)


def _check_free(cur: Any, production_id: str | None, kind: str) -> None:
    cur.execute(
        "SELECT kind FROM studio_jobs WHERE status = 'running' AND production_id IS NULL LIMIT 1"
    )
    row = cur.fetchone()
    maintenance = str(row[0]) if row else ""
    if production_id is not None:
        if maintenance == RESTORE:
            raise JobBusy(RESTORING)
        cur.execute(
            "SELECT kind FROM studio_jobs WHERE status = 'running' AND production_id = %s",
            (production_id,),
        )
        if holder := cur.fetchone():
            raise JobBusy(f"the studio is already working on this production ({holder[0]})")
        # The trash takes this lock too (``studio_deletion``), so nothing gets in between.
        cur.execute(
            "SELECT 1 FROM productions WHERE production_id = %s AND deleted_at IS NOT NULL",
            (production_id,),
        )
        if cur.fetchone():
            raise LookupError("this production is in the trash")
        return
    if kind == RESTORE:
        cur.execute(
            "SELECT 1 FROM studio_jobs WHERE status = 'running' AND production_id IS NOT NULL "
            "LIMIT 1"
        )
        if cur.fetchone():
            raise JobBusy("a production is still being worked on; restore when it is done")
    if maintenance:
        name = MAINTENANCE_NAMES.get(maintenance, maintenance)
        raise JobBusy(f"a {name} is already running")


def renew(settings: Settings, job: Job, *, step: str = "", roles: list[str] | None = None) -> bool:
    """Keep a job for another lease, and say what it is doing.

    False: the job is no longer ours. A lease that ran out can still be renewed while
    nobody has closed the job, so a database that was away for a while does not end a
    healthy run.
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE studio_jobs
            SET lease_until = clock_timestamp() + make_interval(secs => %s),
                step = COALESCE(NULLIF(%s, ''), step),
                roles_json = COALESCE(%s::jsonb, roles_json)
            WHERE job_id = %s AND token = %s AND status = 'running'
            """,
            (lease_s(), step, None if roles is None else json.dumps(roles), job.job_id, job.token),
        )
        return bool(cur.rowcount == 1)


def continue_as(settings: Settings, job: Job, kind: str) -> Job:
    """Turn a held job into the next one without letting go of the production."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE studio_jobs SET kind = %s, started_at = clock_timestamp()
            WHERE job_id = %s AND token = %s AND status = 'running'
            """,
            (kind, job.job_id, job.token),
        )
        if cur.rowcount != 1:
            raise JobBusy("the studio lost its hold on this production; try again")
    return dataclasses.replace(job, kind=kind)


def finish(
    settings: Settings,
    job: Job,
    status: str,
    *,
    error: str | None = None,
    result: dict[str, Any] | None = None,
) -> bool:
    """End a job. False when it was not ours any more (another process closed it)."""
    with get_connection() as conn, conn.cursor() as cur:
        storage_spend.lock_spend(cur)
        cur.execute(
            """
            SELECT job_id, production_id, started_at FROM studio_jobs
            WHERE job_id = %s AND token = %s AND status = 'running' FOR UPDATE
            """,
            (job.job_id, job.token),
        )
        row = cur.fetchone()
        if row is None:
            return False
        _close(cur, row, status, error)
        if job.production_id is None:
            _log_end(cur, job.kind, status, error, result)
        if result is not None:
            cur.execute(
                "UPDATE studio_jobs SET result_json = %s::jsonb WHERE job_id = %s",
                (json.dumps(result, default=str), job.job_id),
            )
    return True


# Orders that went out for a job and have not ended.
_OPEN_ORDERS: Final[str] = """
    SELECT COUNT(*) FROM studio_spend_reservations
    WHERE job_id = %s AND status = 'reserved' AND submitted_at IS NOT NULL
"""


def request_stop(
    settings: Settings,
    production_id: str | None,
    *,
    now: bool = False,
    step: str = "",
) -> dict[str, Any] | None:
    """Ask the running job of a production to stop. ``None`` when nothing is running.

    Without a production it is the benchmark; a backup or a restore is never stopped halfway.

    From the moment this commits the job reserves nothing and sends nothing more: it waits
    for the lock of a reservation, and for the job's row, which an order holds while it is
    marked as sent. ``now``: do not wait for sent orders either. Asking
    again changes nothing, and "now" is never taken back. ``step``: what it is doing, when
    the caller knows it better than the last heartbeat. The process that holds the job
    sees it within seconds (``job_keeper``).
    """
    with get_connection() as conn, conn.cursor() as cur:
        storage_spend.lock_spend(cur)
        cur.execute(
            "SELECT job_id, stop_now, stop_requested_at IS NOT NULL FROM studio_jobs "
            "WHERE status = 'running' AND CASE WHEN %s::text IS NULL "
            "THEN production_id IS NULL AND kind = %s ELSE production_id = %s END FOR UPDATE",
            (production_id, BENCHMARK, production_id),
        )
        row = cur.fetchone()
        if row is None:
            return None
        job_id, was_now, was_asked = row
        if not was_asked or (now and not was_now):
            cur.execute(_OPEN_ORDERS, (job_id,))
            waiting = int(cur.fetchone()[0])
            cur.execute(
                """
                UPDATE studio_jobs
                SET stop_requested_at = COALESCE(stop_requested_at, clock_timestamp()),
                    stop_requested_by = COALESCE(stop_requested_by, %s),
                    stop_now = stop_now OR %s, stop_open_orders = %s,
                    step = COALESCE(NULLIF(%s, ''), step)
                WHERE job_id = %s
                """,
                (storage_audit.acting_as(), now, waiting, step, job_id),
            )
        cur.execute(
            f"SELECT {_COLUMNS} FROM studio_jobs WHERE job_id = %s",  # nosec B608
            (job_id,),
        )
        job = _row(cur.fetchone())
        if not was_asked or (now and not was_now):
            cur.execute("SELECT title FROM productions WHERE production_id = %s", (production_id,))
            title = found[0] if (found := cur.fetchone()) else "Benchmark"
            detail = {"title": title, "work": job["kind"], "step": job["step"]}
            storage_audit.append(
                cur,
                "work_stopped",
                production_id=production_id,
                detail={**detail, "at_once": job["stop_now"], "open_orders": waiting},
            )
        return job


def stops_asked(settings: Settings, job_ids: list[str]) -> dict[str, bool]:
    """Which of these jobs were asked to stop, and whether at once."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT job_id, stop_now FROM studio_jobs "
            "WHERE job_id = ANY(%s) AND stop_requested_at IS NOT NULL",
            (job_ids,),
        )
        return {row[0]: bool(row[1]) for row in cur.fetchall()}


def open_orders(settings: Settings, job_id: str) -> int:
    """How many media orders of a job are at a provider right now."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(_OPEN_ORDERS, (job_id,))
        return int(cur.fetchone()[0])


# ---------------------------------------------------------------------------
# Closing a job
# ---------------------------------------------------------------------------


def recover_expired(settings: Settings) -> list[dict[str, Any]]:
    """Close every job whose process is gone. Returns the jobs that were closed."""
    with get_connection() as conn, conn.cursor() as cur:
        # Without a lock first: on nearly every pass there is nothing to do.
        cur.execute(
            "SELECT 1 FROM studio_jobs "
            "WHERE status = 'running' AND lease_until < clock_timestamp() LIMIT 1"
        )
        if cur.fetchone() is None:
            return []
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
        return _recover(cur)


def _recover(cur: Any) -> list[dict[str, Any]]:
    """Close the expired jobs inside the caller's transaction, which holds ``_LOCK_KEY``."""
    expired = "status = 'running' AND lease_until < clock_timestamp()"
    cur.execute(f"SELECT 1 FROM studio_jobs WHERE {expired} LIMIT 1")  # nosec B608
    if cur.fetchone() is None:
        return []
    storage_spend.lock_spend(cur)
    cur.execute(
        f"SELECT job_id, production_id, started_at, kind, request_id "  # nosec B608
        f"FROM studio_jobs WHERE {expired} FOR UPDATE SKIP LOCKED"
    )
    rows = cur.fetchall()
    for row in rows:
        _close(cur, row[:3], "interrupted", GONE)
    for row in rows:
        if row[1] is None and row[3] not in _LOG_THEMSELVES:  # nobody's request ended it
            detail = {"error": GONE}
            storage_audit.append(cur, f"{row[3]}_interrupted", detail=detail, actor=SYSTEM)
    names = ("job_id", "production_id", "kind", "request_id")
    return [dict(zip(names, (*row[:2], *row[3:5]), strict=True)) for row in rows]


def _close(cur: Any, row: Any, status: str, error: str | None) -> None:
    """End one locked job and put its production in order. Needs the spend lock.

    ``row`` is ``(job_id, production_id, started_at)``.
    """
    job_id, production_id, started_at = row
    cur.execute(
        """
        UPDATE studio_jobs
        SET status = %s, error = %s, lease_until = NULL, roles_json = '[]'::jsonb,
            finished_at = clock_timestamp()
        WHERE job_id = %s
        """,
        (status, (error or "")[:500] or None, job_id),
    )
    if production_id is None:
        storage_spend.close_reservations(cur, job_id)  # the benchmark's
        return
    # The order that ``record_asset`` locks in.
    cur.execute("SELECT 1 FROM productions WHERE production_id = %s FOR UPDATE", (production_id,))
    storage_spend.close_reservations(cur, job_id)
    _tidy_shots(cur, production_id, started_at)


def _tidy_shots(cur: Any, production_id: str, started_at: Any) -> None:
    """Close what a job left half made. After a job that ended well there is nothing to do.

    A clip that was stored and recorded is kept, even when its take or its shot did not get
    to say so; anything else is filmed again by the next run.
    """
    cur.execute(
        """
        UPDATE production_takes t
        SET status = 'succeeded', asset_id = a.asset_id, updated_at = NOW()
        FROM production_assets a
        WHERE t.production_id = %s AND t.status = 'running' AND t.created_at >= %s
          AND a.production_id = t.production_id AND a.metadata_json->>'take_id' = t.take_id
        """,
        (production_id, started_at),
    )
    cur.execute(
        """
        UPDATE production_takes
        SET status = 'failed', updated_at = NOW(),
            review_notes = COALESCE(review_notes || ' ', '') || '(interrupted)'
        WHERE production_id = %s AND status = 'running' AND created_at >= %s
        """,
        (production_id, started_at),
    )
    # A shot becomes ``generating`` just before its takes start, so a newer take is one of
    # this attempt and an older one is what is being replaced.
    cur.execute(
        """
        UPDATE production_shots s
        SET status = CASE WHEN EXISTS (
                SELECT 1 FROM production_takes t
                WHERE t.shot_id = s.shot_id AND t.status = 'succeeded'
                  AND t.asset_id IS NOT NULL AND t.created_at >= s.updated_at
            ) THEN 'generated' ELSE 'planned' END,
            updated_at = NOW()
        WHERE s.production_id = %s AND s.status = 'generating'
        """,
        (production_id,),
    )


def keep_maintenance(cur: Any) -> None:
    """Before a restore replaces every row: set the restore's own job aside."""
    cur.execute(
        "CREATE TEMP TABLE kept_job ON COMMIT DROP AS SELECT * FROM studio_jobs "
        "WHERE status = 'running' AND production_id IS NULL"
    )


def after_restore(cur: Any) -> None:
    """After a restore loaded its rows: nothing in them is running, whatever they say.

    A backup made during a shoot holds that shoot as running. It is closed like a job whose
    process is gone. The restore's own job comes back, with time to say that it is done.
    """
    storage_spend.lock_spend(cur)
    # The backup that holds these rows was running when it copied them, and it did finish.
    cur.execute(
        """
        UPDATE studio_jobs SET status = 'finished', lease_until = NULL, finished_at = started_at
        WHERE status = 'running' AND production_id IS NULL
        """
    )
    cur.execute(
        "SELECT job_id, production_id, started_at FROM studio_jobs WHERE status = 'running'"
    )
    for row in cur.fetchall():
        _close(cur, row, "interrupted", "the backup was made while this was running")
    cur.execute("DELETE FROM studio_jobs WHERE job_id IN (SELECT job_id FROM kept_job)")
    cur.execute("INSERT INTO studio_jobs SELECT * FROM kept_job")
    cur.execute(
        """
        UPDATE studio_jobs SET lease_until = clock_timestamp() + make_interval(secs => %s)
        WHERE status = 'running'
        """,
        (lease_s(),),
    )


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def running_job(settings: Settings, production_id: str) -> dict[str, Any] | None:
    """What the studio is doing on a production right now, whichever process does it."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"SELECT {_COLUMNS} FROM studio_jobs "  # nosec B608
            "WHERE production_id = %s AND status = 'running'",
            (production_id,),
        )
        row = cur.fetchone()
    return _row(row) if row else None


def production_jobs(
    settings: Settings, production_id: str
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """The running job, and the last run if it was interrupted or stopped and nothing ran
    since."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"""
            (SELECT {_COLUMNS} FROM studio_jobs
             WHERE production_id = %s AND status = 'running')
            UNION ALL
            (SELECT {_COLUMNS} FROM studio_jobs
             WHERE production_id = %s AND kind = ANY(%s)
             ORDER BY started_at DESC LIMIT 1)
            """,  # nosec B608
            (production_id, production_id, list(RUN_KINDS)),
        )
        rows = [_row(row) for row in cur.fetchall()]
    running = next((r for r in rows if r["status"] == "running"), None)
    broken = next((r for r in rows if r["status"] in {"interrupted", "stopped"}), None)
    return running, broken


def broken_step(settings: Settings, production_id: str) -> dict[str, Any] | None:
    """The last job, when it was one step that did not get to its end."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"SELECT {_COLUMNS} FROM studio_jobs "  # nosec B608
            "WHERE production_id = %s ORDER BY started_at DESC LIMIT 1",
            (production_id,),
        )
        row = cur.fetchone()
    job = _row(row) if row else None
    if job is None or job["kind"] not in STEP_KINDS or job["status"] in {"running", "finished"}:
        return None
    return job


def last_benchmark(settings: Settings) -> dict[str, Any] | None:
    """The benchmark that is running, or the one that ran last."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"SELECT {_COLUMNS} FROM studio_jobs "  # nosec B608
            "WHERE production_id IS NULL AND kind = %s ORDER BY started_at DESC LIMIT 1",
            (BENCHMARK,),
        )
        row = cur.fetchone()
    return _row(row) if row else None


def running_jobs(settings: Settings) -> list[dict[str, Any]]:
    """Every job whose process is alive."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"SELECT {_COLUMNS} FROM studio_jobs "  # nosec B608
            "WHERE status = 'running' AND lease_until > clock_timestamp()"
        )
        rows = cur.fetchall()
    return [_row(row) for row in rows]


def run_states(settings: Settings) -> dict[str, str]:
    """For each production with a run: the status of the newest one."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT DISTINCT ON (production_id) production_id, status FROM studio_jobs
            WHERE production_id IS NOT NULL AND kind = ANY(%s)
            ORDER BY production_id, started_at DESC
            """,
            (list(RUN_KINDS),),
        )
        rows = cur.fetchall()
    return {row[0]: row[1] for row in rows}


def needing_attention(
    settings: Settings, *, failed: timedelta, long: timedelta
) -> list[dict[str, Any]]:
    """The newest job of each production, or of each kind for the whole studio, when it
    failed lately (and nothing ran since), hangs, or runs very long. Never what it said.

    A stop is a person's own choice. The upkeep keeps its own record of what failed.
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT * FROM (
                SELECT DISTINCT ON (j.production_id, CASE WHEN j.production_id IS NULL
                                                          THEN j.kind END)
                    j.job_id, j.production_id, j.kind, j.status, j.started_at, j.finished_at,
                    j.request_id,
                    CASE
                        WHEN j.status IN ('failed', 'interrupted')
                             AND j.finished_at > clock_timestamp() - %(failed)s THEN 'failed'
                        WHEN j.status = 'running'
                             AND j.lease_until < clock_timestamp() - INTERVAL '1 minute'
                            THEN 'stuck'
                        WHEN j.status = 'running'
                             AND j.started_at < clock_timestamp() - %(long)s THEN 'long'
                    END AS problem
                FROM studio_jobs j
                LEFT JOIN productions p USING (production_id)
                WHERE j.production_id IS NULL
                   OR (p.deleted_at IS NULL AND p.status <> 'cancelled')
                ORDER BY j.production_id, CASE WHEN j.production_id IS NULL THEN j.kind END,
                         j.started_at DESC
            ) newest
            WHERE problem IS NOT NULL
              AND NOT (problem = 'failed' AND EXISTS (
                  SELECT 1 FROM studio_upkeep u
                  WHERE u.task = newest.kind AND u.last_error IS NOT NULL
                    AND newest.production_id IS NULL))
            ORDER BY started_at DESC LIMIT 50
            """,
            {"failed": failed, "long": long},
        )
        rows = cur.fetchall()
    return [
        {
            "job_id": row[0],
            "production_id": row[1],
            "kind": row[2],
            "status": row[3],
            "started_at": _to_iso(row[4]),
            "finished_at": _to_iso(row[5]) if row[5] else None,
            "request_id": row[6],
            "problem": row[7],
        }
        for row in rows
    ]


def last_maintenance(settings: Settings) -> dict[str, Any] | None:
    """The backup, restore or restore test that is running, or the last one of the past day."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT {_COLUMNS} FROM studio_jobs
            WHERE production_id IS NULL AND kind NOT IN ('{UPKEEP}', '{BENCHMARK}')
              AND (status = 'running' OR finished_at > NOW() - INTERVAL '1 day')
            ORDER BY (status = 'running') DESC, started_at DESC LIMIT 1
            """  # nosec B608
        )
        row = cur.fetchone()
    return _row(row) if row else None

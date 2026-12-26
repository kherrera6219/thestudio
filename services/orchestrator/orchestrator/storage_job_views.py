"""storage_job_views.py: how the jobs stand, for the pages and for what waits on them."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from . import storage_jobs
from .settings import Settings
from .storage_core import _to_iso, get_connection


def running_job(settings: Settings, production_id: str) -> dict[str, Any] | None:
    """What the studio is doing on a production right now, whichever process does it."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"SELECT {storage_jobs.COLUMNS} FROM studio_jobs "  # nosec B608
            "WHERE production_id = %s AND status = 'running'",
            (production_id,),
        )
        row = cur.fetchone()
    return storage_jobs.job_row(row) if row else None


def production_jobs(
    settings: Settings, production_id: str
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """The running job, and the last run if it was interrupted or stopped and nothing ran
    since."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"""
            (SELECT {storage_jobs.COLUMNS} FROM studio_jobs
             WHERE production_id = %s AND status = 'running')
            UNION ALL
            (SELECT {storage_jobs.COLUMNS} FROM studio_jobs
             WHERE production_id = %s AND kind = ANY(%s)
             ORDER BY started_at DESC LIMIT 1)
            """,  # nosec B608
            (production_id, production_id, list(storage_jobs.RUN_KINDS)),
        )
        rows = [storage_jobs.job_row(row) for row in cur.fetchall()]
    running = next((r for r in rows if r["status"] == "running"), None)
    broken = next((r for r in rows if r["status"] in {"interrupted", "stopped"}), None)
    return running, broken


def broken_step(settings: Settings, production_id: str) -> dict[str, Any] | None:
    """The last job, when it was one step that did not get to its end."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"SELECT {storage_jobs.COLUMNS} FROM studio_jobs "  # nosec B608
            "WHERE production_id = %s ORDER BY started_at DESC LIMIT 1",
            (production_id,),
        )
        row = cur.fetchone()
    job = storage_jobs.job_row(row) if row else None
    if (
        job is None
        or job["kind"] not in storage_jobs.STEP_KINDS
        or job["status"] in {"running", "finished"}
    ):
        return None
    return job


def last_benchmark(settings: Settings) -> dict[str, Any] | None:
    """The benchmark that is running, or the one that ran last."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"SELECT {storage_jobs.COLUMNS} FROM studio_jobs "  # nosec B608
            "WHERE production_id IS NULL AND kind = %s ORDER BY started_at DESC LIMIT 1",
            (storage_jobs.BENCHMARK,),
        )
        row = cur.fetchone()
    return storage_jobs.job_row(row) if row else None


def running_jobs(settings: Settings) -> list[dict[str, Any]]:
    """Every job whose process is alive."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"SELECT {storage_jobs.COLUMNS} FROM studio_jobs "  # nosec B608
            "WHERE status = 'running' AND lease_until > clock_timestamp()"
        )
        rows = cur.fetchall()
    return [storage_jobs.job_row(row) for row in rows]


def run_states(settings: Settings) -> dict[str, str]:
    """For each production with a run: the status of the newest one."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT DISTINCT ON (production_id) production_id, status FROM studio_jobs
            WHERE production_id IS NOT NULL AND kind = ANY(%s)
            ORDER BY production_id, started_at DESC
            """,
            (list(storage_jobs.RUN_KINDS),),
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
            SELECT {storage_jobs.COLUMNS} FROM studio_jobs
            WHERE production_id IS NULL AND kind NOT IN ('{storage_jobs.UPKEEP}', '{storage_jobs.BENCHMARK}')
              AND (status = 'running' OR finished_at > NOW() - INTERVAL '1 day')
            ORDER BY (status = 'running') DESC, started_at DESC LIMIT 1
            """  # nosec B608
        )
        row = cur.fetchone()
    return storage_jobs.job_row(row) if row else None

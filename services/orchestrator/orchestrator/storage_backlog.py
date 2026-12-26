"""storage_backlog.py: how many productions there are, and which may wait for a person.

The operations views ask this every few seconds for as long as the console is open, so the
database does the counting and gives back only the few that can be waiting. Reading every
production for it took longer with each film that was made.
"""

from __future__ import annotations

from typing import Any

from .settings import Settings
from .storage_core import _to_iso, get_connection
from .storage_jobs import RUN_KINDS
from .studio import workload


def status_counts(settings: Settings) -> dict[str, int]:
    """The number of productions in each status, without the trash."""
    with get_connection() as conn, conn.cursor() as cur:
        return _counts(cur)


def _counts(cur: Any) -> dict[str, int]:
    cur.execute("SELECT status, COUNT(*) FROM productions WHERE deleted_at IS NULL GROUP BY status")
    return {str(row[0]): int(row[1]) for row in cur.fetchall()}


def read(settings: Settings) -> dict[str, Any]:
    """``workload.backlog`` of the whole studio."""
    with get_connection() as conn, conn.cursor() as cur:
        counts = _counts(cur)
        cur.execute(
            """
            SELECT p.production_id, p.title, p.status, p.updated_at,
                   CASE WHEN jsonb_typeof(p.metadata_json->'pipeline') = 'object'
                        THEN LEFT(p.metadata_json->'pipeline'->>'status', 60) END,
                   (SELECT j.status FROM studio_jobs j
                    WHERE j.production_id = p.production_id AND j.kind = ANY(%s)
                    ORDER BY j.started_at DESC LIMIT 1)
            FROM productions p
            WHERE p.deleted_at IS NULL AND p.status = ANY(%s)
            """,
            (list(RUN_KINDS), list(workload.MAY_WAIT)),
        )
        rows = cur.fetchall()
    productions = [
        {
            "production_id": row[0],
            "title": row[1],
            "status": row[2],
            "updated_at": _to_iso(row[3]),
            "run_status": row[4],
        }
        for row in rows
    ]
    runs = {row[0]: row[5] for row in rows if row[5]}
    return workload.backlog(productions, runs, counts=counts)

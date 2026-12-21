"""storage_benchmark.py — theStudio benchmark runs (V017, build-out PR 8)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from .settings import Settings
from .storage_core import get_connection


def _row(row: Any) -> dict[str, Any]:
    average = row[2]
    created = row[5]
    results = row[3] if isinstance(row[3], list) else json.loads(row[3] or "[]")
    models = row[4] if isinstance(row[4], dict) else json.loads(row[4] or "{}")
    return {
        "run_id": row[0],
        "label": row[1],
        "aggregate": {
            "average": float(average) if isinstance(average, Decimal | float | int) else None
        },
        "results": results,
        "models": models,
        "created_at": created.isoformat() if isinstance(created, datetime) else str(created),
    }


def record_run(
    settings: Settings,
    *,
    label: str,
    average_score: float | None,
    results: list[dict[str, Any]],
    models: dict[str, Any],
) -> dict[str, Any]:
    """Store one benchmark run and return it."""
    run_id = f"bench-{uuid.uuid4().hex[:12]}"
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO studio_benchmark_runs
                    (run_id, label, average_score, results_json, models_json)
                VALUES (%s, %s, %s, %s::jsonb, %s::jsonb)
                RETURNING run_id, label, average_score, results_json, models_json, created_at
                """,
                (
                    run_id,
                    str(label or "")[:120],
                    average_score,
                    json.dumps(results),
                    json.dumps(models),
                ),
            )
            return _row(cur.fetchone())


def list_runs(settings: Settings, *, limit: int = 20) -> list[dict[str, Any]]:
    """Recent benchmark runs, newest first."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT run_id, label, average_score, results_json, models_json, created_at
                FROM studio_benchmark_runs ORDER BY created_at DESC, run_id DESC LIMIT %s
                """,
            (max(1, min(int(limit), 200)),),
        )
        return [_row(r) for r in cur.fetchall()]

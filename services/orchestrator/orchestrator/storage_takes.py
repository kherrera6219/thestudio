"""storage_takes.py: the takes of each shot, and which one the cut uses."""

from __future__ import annotations

import json
from typing import Any

from . import storage_rows, storage_takes
from .settings import Settings
from .storage_core import get_connection
from .studio import production_records as pr
from .studio import routing


def record_take(
    settings: Settings,
    production_id: str,
    shot_plan_id: str,
    *,
    provider: str | None = None,
    model: str | None = None,
    prompt: str | None = None,
    status: str = "queued",
    asset_id: str | None = None,
    cost_usd: float | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Record a generation attempt for a shot; takes are numbered per shot."""
    safe_status = pr.check_take_status(status)
    if safe_status == "selected":
        raise pr.ProductionError("record the take first, then select it")
    cost = pr.clean_money(cost_usd, "cost_usd") or 0.0
    shot_id = pr.scoped_id(production_id, shot_plan_id)
    with get_connection() as conn, conn.cursor() as cur:
        current = storage_rows.lock_production(cur, production_id)
        if current["status"] in {"delivered", "cancelled"}:
            raise pr.ProductionError(f"the production is {current['status']}")
        storage_rows.shot_in_production(cur, production_id, shot_id)
        storage_rows.asset_in_production(cur, production_id, asset_id)
        storage_rows.charge(cur, current, production_id, cost)
        cur.execute(
            "SELECT COALESCE(MAX(take_number), 0) + 1 FROM production_takes WHERE shot_id = %s",
            (shot_id,),
        )
        take_number = int(cur.fetchone()[0])
        cur.execute(
            storage_rows.q(
                """
                INSERT INTO production_takes (
                    take_id, production_id, shot_id, take_number, asset_id, provider, model,
                    prompt, status, cost_usd, metadata_json
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                RETURNING {cols}
                """,
                cols=storage_rows.TAKE_COLUMNS,
            ),
            (
                pr.new_id("take"),
                production_id,
                shot_id,
                take_number,
                asset_id,
                provider,
                model,
                pr.clean_text(prompt) or None,
                safe_status,
                cost,
                json.dumps(metadata if isinstance(metadata, dict) else {}),
            ),
        )
        row = cur.fetchone()
    return storage_rows.row_to_take(row)


def list_takes(settings: Settings, production_id: str, shot_plan_id: str) -> list[dict[str, Any]]:
    """List every take of one shot in take order."""
    shot_id = pr.scoped_id(production_id, shot_plan_id)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            storage_rows.q(
                """
                SELECT {cols} FROM production_takes
                WHERE production_id = %s AND shot_id = %s AND {seen}
                ORDER BY take_number
                """,
                cols=storage_rows.TAKE_COLUMNS,
                seen=storage_rows.not_in_trash("production_takes"),
            ),
            (production_id, shot_id),
        )
        rows = cur.fetchall()
    return [storage_rows.row_to_take(row) for row in rows]


def list_production_takes(settings: Settings, production_id: str) -> list[dict[str, Any]]:
    """Every take of a production, shot by shot (the storage policy reads them all)."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            storage_rows.q(
                """
                SELECT {cols} FROM production_takes
                WHERE production_id = %s
                ORDER BY shot_id, take_number
                """,
                cols=storage_rows.TAKE_COLUMNS,
            ),
            (production_id,),
        )
        rows = cur.fetchall()
    return [storage_rows.row_to_take(row) for row in rows]


def update_take(
    settings: Settings,
    production_id: str,
    take_id: str,
    *,
    status: str | None = None,
    score: float | None = None,
    review_notes: str | None = None,
    asset_id: str | None = None,
) -> dict[str, Any]:
    """Update a take. Selecting one makes it the shot's chosen take and unselects the rest."""
    safe_status = pr.check_take_status(status) if status is not None else None
    with get_connection() as conn, conn.cursor() as cur:
        storage_rows.lock_production(cur, production_id)
        cur.execute(
            storage_rows.q(
                """
                SELECT {cols} FROM production_takes
                WHERE production_id = %s AND take_id = %s
                FOR UPDATE
                """,
                cols=storage_rows.TAKE_COLUMNS,
            ),
            (production_id, take_id),
        )
        existing = cur.fetchone()
        if not existing:
            raise LookupError("take not found in this production")
        take = storage_rows.row_to_take(existing)
        storage_rows.asset_in_production(cur, production_id, asset_id)
        if safe_status == "selected":
            if take["status"] not in {"succeeded", "selected"}:
                raise pr.ProductionError("only a succeeded take can be selected")
            cur.execute(
                """
                    UPDATE production_takes SET status = 'succeeded', updated_at = NOW()
                    WHERE shot_id = %s AND status = 'selected' AND take_id <> %s
                    """,
                (existing[2], take_id),
            )
            cur.execute(
                """
                    UPDATE production_shots
                    SET selected_take_id = %s, status = 'approved', updated_at = NOW()
                    WHERE shot_id = %s
                    """,
                (take_id, existing[2]),
            )
        elif take["status"] == "selected" and safe_status is not None:
            cur.execute(
                """
                    UPDATE production_shots
                    SET selected_take_id = NULL, status = 'generated', updated_at = NOW()
                    WHERE shot_id = %s AND selected_take_id = %s
                    """,
                (existing[2], take_id),
            )
        cur.execute(
            storage_rows.q(
                """
                UPDATE production_takes SET
                    status = COALESCE(%s, status),
                    score = COALESCE(%s, score),
                    review_notes = COALESCE(%s, review_notes),
                    asset_id = COALESCE(%s, asset_id),
                    updated_at = NOW()
                WHERE take_id = %s
                RETURNING {cols}
                """,
                cols=storage_rows.TAKE_COLUMNS,
            ),
            (
                safe_status,
                score,
                pr.clean_text(review_notes) if review_notes is not None else None,
                asset_id,
                take_id,
            ),
        )
        row = cur.fetchone()
    return storage_rows.row_to_take(row)


def selected_assets(
    settings: Any, production_id: str, plan: list[dict[str, Any]]
) -> dict[str, str]:
    """The clip each shot uses: your selected take, else its model comparison's winner."""
    chosen: dict[str, str] = routing.comparison_winners(plan)
    for scene in plan:
        for shot in scene.get("shots") or []:
            take_id = shot.get("selected_take_id")
            if not take_id:
                continue
            for take in storage_takes.list_takes(settings, production_id, shot["id"]):
                if take["take_id"] == take_id and take.get("asset_id"):
                    chosen[shot["id"]] = take["asset_id"]
    return chosen

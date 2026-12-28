"""storage_rows.py: the rows of a production's tables, and what several storage modules do with them."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from psycopg import sql

from .storage_core import _json_to_dict, _json_to_list, _to_iso
from .studio import production_records as pr

PRODUCTION_COLUMNS = """
    production_id, project_id, mission_id, title, tier, status, target_runtime_s,
    brief_json, brief_locked_at, cost_estimate_usd, cost_cap_usd, cost_actual_usd,
    metadata_json, created_by, created_at, updated_at
"""

SHOT_COLUMNS = """
    shot_id, production_id, scene_id, ordinal, description, duration_s, style,
    location, camera, dialogue, characters_json, status, selected_take_id,
    metadata_json, created_at, updated_at
"""

ASSET_COLUMNS = """
    asset_id, production_id, shot_id, kind, role, uri, content_digest, mime_type,
    duration_s, width, height, provider, model, cost_usd, metadata_json, created_at
"""

TAKE_COLUMNS = """
    take_id, production_id, shot_id, take_number, asset_id, provider, model, prompt,
    status, score, review_notes, cost_usd, metadata_json, created_at, updated_at
"""


def q(template: str, **parts: str) -> sql.Composed:
    """Compose a query from fixed SQL fragments; values always go in as parameters."""
    return sql.SQL(template).format(**{key: sql.SQL(value) for key, value in parts.items()})


def num(value: Any) -> float | None:
    """A number from the database as a float."""
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    return float(value)


def iso_or_none(value: Any) -> str | None:
    """A time as ISO text; no time stays None."""
    return None if value is None else _to_iso(value)


def lock_production(cur: Any, production_id: str) -> dict[str, Any]:
    """Lock and read one production that is not in the trash, or raise LookupError."""
    cur.execute(
        q(
            "SELECT {cols} FROM productions WHERE production_id = %s AND deleted_at IS NULL "
            "FOR UPDATE",
            cols=PRODUCTION_COLUMNS,
        ),
        (production_id,),
    )
    row = cur.fetchone()
    if not row:
        raise LookupError("production not found")
    return row_to_production(row)


def shot_in_production(cur: Any, production_id: str, shot_id: str) -> None:
    """Raise LookupError unless the shot belongs to the production."""
    cur.execute(
        "SELECT 1 FROM production_shots WHERE production_id = %s AND shot_id = %s",
        (production_id, shot_id),
    )
    if not cur.fetchone():
        raise LookupError("shot not found in this production")


def asset_in_production(cur: Any, production_id: str, asset_id: str | None) -> None:
    """Raise LookupError unless the file, if one is given, belongs to the production."""
    if not asset_id:
        return
    cur.execute(
        "SELECT 1 FROM production_assets WHERE production_id = %s AND asset_id = %s",
        (production_id, asset_id),
    )
    if not cur.fetchone():
        raise LookupError("asset not found in this production")


def charge(cur: Any, current: dict[str, Any], production_id: str, cost: float) -> None:
    """Add a cost to a locked production, within its cap."""
    pr.check_spend(current["cost_cap_usd"], current["cost_actual_usd"], cost)
    if cost > 0:
        cur.execute(
            """
            UPDATE productions
            SET cost_actual_usd = cost_actual_usd + %s, updated_at = NOW()
            WHERE production_id = %s
            """,
            (cost, production_id),
        )


def charge_reserved(cur: Any, production_id: str, cost: float) -> None:
    """Add a cost that was reserved, and so checked against the cap, before."""
    if cost > 0:
        cur.execute(
            """
            UPDATE productions
            SET cost_actual_usd = cost_actual_usd + %s, updated_at = NOW()
            WHERE production_id = %s
            """,
            (cost, production_id),
        )


def not_in_trash(table: str) -> str:
    """For reads by a production's id that do not read the production itself."""
    return (
        # The table is a name written in this code, never one from a request.
        f"NOT EXISTS (SELECT 1 FROM productions gone WHERE gone.production_id = "  # nosec B608
        f"{table}.production_id AND gone.deleted_at IS NOT NULL)"
    )


def row_to_production(row: Any) -> dict[str, Any]:
    """Map a ``productions`` row to the API shape, with the remaining budget."""
    cap = num(row[10])
    actual = num(row[11]) or 0.0
    return {
        "production_id": row[0],
        "project_id": row[1],
        "mission_id": row[2],
        "title": row[3],
        "tier": row[4],
        "status": row[5],
        "target_runtime_s": num(row[6]),
        "brief": _json_to_dict(row[7]),
        "brief_locked_at": iso_or_none(row[8]),
        "cost_estimate_usd": num(row[9]),
        "cost_cap_usd": cap,
        "cost_actual_usd": actual,
        "cost_remaining_usd": pr.remaining_budget(cap, actual),
        "metadata": _json_to_dict(row[12]),
        "created_by": row[13],
        "created_at": _to_iso(row[14]),
        "updated_at": _to_iso(row[15]),
    }


def row_to_summary(row: Any) -> dict[str, Any]:
    """Map a row of ``_SUMMARY_COLUMNS``: a production as a list shows it."""
    summary = {
        "production_id": row[0],
        "title": row[1],
        "tier": row[2],
        "status": row[3],
        "target_runtime_s": num(row[4]),
        "cost_cap_usd": num(row[5]),
        "cost_actual_usd": num(row[6]) or 0.0,
        "created_at": _to_iso(row[7]),
        "updated_at": _to_iso(row[8]),
        "sample": bool(row[9]),
        # How the last production run ended; the operations views read it.
        "run_status": row[10],
    }
    if row[11] is not None:
        summary |= {"deleted_at": _to_iso(row[11]), "deleted_by": row[12]}
    return summary


def row_to_shot(row: Any) -> dict[str, Any]:
    """Map a ``production_shots`` row, using the plan's own shot and scene ids."""
    metadata = _json_to_dict(row[13])
    return {
        "id": pr.plan_id(row[0]),
        "scene_id": pr.plan_id(row[2]),
        "ordinal": row[3],
        "description": row[4],
        "duration_s": num(row[5]),
        "style": row[6],
        "location": row[7],
        "camera": row[8],
        "dialogue": row[9],
        "characters": _json_to_list(row[10]),
        "vfx": metadata.get("vfx") is True,
        "narration": str(metadata.get("narration") or ""),
        "status": row[11],
        "selected_take_id": row[12],
        "metadata": metadata,
        "created_at": _to_iso(row[14]),
        "updated_at": _to_iso(row[15]),
    }


def row_to_asset(row: Any) -> dict[str, Any]:
    """Map a ``production_assets`` row."""
    return {
        "asset_id": row[0],
        "production_id": row[1],
        "shot_id": pr.plan_id(row[2]) if row[2] else None,
        "kind": row[3],
        "role": row[4],
        "uri": row[5],
        "content_digest": row[6],
        "mime_type": row[7],
        "duration_s": num(row[8]),
        "width": row[9],
        "height": row[10],
        "provider": row[11],
        "model": row[12],
        "cost_usd": num(row[13]) or 0.0,
        "metadata": _json_to_dict(row[14]),
        "created_at": _to_iso(row[15]),
    }


def row_to_take(row: Any) -> dict[str, Any]:
    """Map a ``production_takes`` row."""
    return {
        "take_id": row[0],
        "production_id": row[1],
        "shot_id": pr.plan_id(row[2]),
        "take_number": row[3],
        "asset_id": row[4],
        "provider": row[5],
        "model": row[6],
        "prompt": row[7],
        "status": row[8],
        "score": num(row[9]),
        "review_notes": row[10],
        "cost_usd": num(row[11]) or 0.0,
        "metadata": _json_to_dict(row[12]),
        "created_at": _to_iso(row[13]),
        "updated_at": _to_iso(row[14]),
    }

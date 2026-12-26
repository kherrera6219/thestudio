"""storage_changes.py: carrying out a change plan in one transaction.

The shot plan is fixed once filming starts, except here: the user's screening notes, as the
plan they agreed to (``studio/changes.py``). Either every change is written or none is.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from . import storage_audit
from .settings import Settings
from .storage_core import get_connection
from .storage_productions import _lock_production_row
from .studio import art, changes
from .studio import production_records as pr

MAX_REVISIONS = 10


def _update_shot(
    cur: Any, production_id: str, sid: str, fields: Mapping[str, Any], at: str
) -> None:
    """Write a shot's new text and length, and keep what it said before."""
    shot_id = pr.scoped_id(production_id, sid)
    cur.execute(
        """
        SELECT description, duration_s, camera, dialogue, metadata_json
        FROM production_shots WHERE production_id = %s AND shot_id = %s FOR UPDATE
        """,
        (production_id, shot_id),
    )
    row = cur.fetchone()
    if not row:
        raise LookupError(f"shot {sid} not found in this production")
    meta = row[4] or {}
    before = {
        "description": row[0],
        "duration_s": float(row[1] or 0),
        "camera": row[2] or "",
        "dialogue": row[3] or "",
        "narration": str(meta.get("narration") or ""),
    }
    revision = {"at": at, "before": {key: before[key] for key in fields}}
    patch: dict[str, Any] = {
        "revisions": [*(meta.get("revisions") or []), revision][-MAX_REVISIONS:]
    }
    if "narration" in fields:
        patch["narration"] = fields["narration"]
    cur.execute(
        """
        UPDATE production_shots SET
            description = COALESCE(%s, description),
            duration_s = COALESCE(%s, duration_s),
            camera = COALESCE(%s, camera),
            dialogue = COALESCE(%s, dialogue),
            metadata_json = metadata_json || %s::jsonb,
            updated_at = NOW()
        WHERE shot_id = %s
        """,
        (
            fields.get("description"),
            fields.get("duration_s"),
            fields.get("camera"),
            fields.get("dialogue"),
            json.dumps(patch),
            shot_id,
        ),
    )


def _film_again(cur: Any, production_id: str, sid: str) -> None:
    """Put a shot back in line for a new clip; no earlier choice of take survives that."""
    shot_id = pr.scoped_id(production_id, sid)
    cur.execute(
        """
        UPDATE production_shots SET
            status = 'planned', selected_take_id = NULL, updated_at = NOW(),
            metadata_json = CASE WHEN metadata_json ? 'model_comparison'
                THEN jsonb_set(metadata_json, '{model_comparison,winner_asset_id}', 'null')
                ELSE metadata_json END
        WHERE production_id = %s AND shot_id = %s
        """,
        (production_id, shot_id),
    )
    if cur.rowcount != 1:
        raise LookupError(f"shot {sid} not found in this production")
    cur.execute(
        """
        UPDATE production_takes SET status = 'succeeded', updated_at = NOW()
        WHERE production_id = %s AND shot_id = %s AND status = 'selected'
        """,
        (production_id, shot_id),
    )


def _replace_sound(
    cur: Any, production_id: str, kind: str, sid: str | None, *, drop: bool = False
) -> None:
    """Have the sound passes make this file again. With ``drop`` the old one is not used at all."""
    cur.execute(
        """
        UPDATE production_assets SET metadata_json = metadata_json || %s::jsonb
        WHERE production_id = %s AND kind = %s AND (%s::text IS NULL OR shot_id = %s)
        """,
        (
            json.dumps({"superseded": True, **({"dropped": True} if drop else {})}),
            production_id,
            kind,
            sid,
            pr.scoped_id(production_id, sid) if sid else None,
        ),
    )


def apply_plan(
    settings: Settings, production_id: str, plan_id: str, item_ids: Sequence[str]
) -> dict[str, Any]:
    """Write the chosen items of the waiting plan to the shots and mark its notes settled."""
    at = datetime.now(UTC).isoformat()
    with get_connection() as conn, conn.cursor() as cur:
        production = _lock_production_row(cur, production_id)
        meta = production["metadata"]
        if production["status"] != "in_production":
            raise pr.ProductionError("changes are made after a cut is sent back")
        plan = changes.current_plan(meta)
        if plan is None or plan.get("id") != plan_id:
            raise pr.ProductionError("the plan has changed; look at the new one first")
        items = [i for i in plan["items"] if i["id"] in set(item_ids)]
        looks = dict(meta.get("look_changes") or {})
        updates: dict[str, Any] = {}
        for item in items:
            kind, sid, fields = item["kind"], item["shot_id"], item["fields"]
            if kind in {"film", "retime", "narration"}:
                _update_shot(cur, production_id, sid, fields, at)
            if kind in {"film", "retime"}:
                # The old effects were made for the old picture and length.
                _replace_sound(cur, production_id, "sfx", sid)
            elif kind == "narration":
                _replace_sound(cur, production_id, "voice", sid, drop=not fields["narration"])
            elif kind in {"leave_out", "bring_back"}:
                cur.execute(
                    """
                    UPDATE production_shots
                    SET metadata_json = metadata_json || %s::jsonb, updated_at = NOW()
                    WHERE production_id = %s AND shot_id = %s
                    """,
                    (
                        json.dumps({"left_out": kind == "leave_out"}),
                        production_id,
                        pr.scoped_id(production_id, sid),
                    ),
                )
            elif kind == "look":
                subject = item["subject"]
                looks[subject] = {
                    "kind": subject.partition(":")[0],
                    "name": item["name"],
                    "look": fields["look"],
                }
                updates["look_changes"] = looks
                cur.execute(
                    """
                    UPDATE production_assets
                    SET metadata_json = metadata_json || jsonb_build_object('art_review',
                        COALESCE(metadata_json->'art_review', '{}'::jsonb) || %s::jsonb)
                    WHERE production_id = %s AND metadata_json->>'subject' = %s
                      AND role IN ('character_ref', 'location_ref')
                    """,
                    (json.dumps({"verdict": art.REPLACED}), production_id, subject),
                )
            elif kind == "music":
                updates["score_wanted"] = fields["music"]
                _replace_sound(cur, production_id, "music", None)
        for sid in changes.filmed_shots(items, []):
            _film_again(cur, production_id, sid)
        chosen = {i["id"] for i in items}
        applied: dict[str, Any] = {
            **plan,
            "status": changes.APPLIED,
            "applied_at": at,
            "agreed_usd": changes.total_usd(plan, items),
            "skipped": [i["id"] for i in plan["items"] if i["id"] not in chosen],
        }
        updates["changes"] = applied
        # The plan is replaced by the next one; what was chosen stays, for the creative record.
        chosen_now = {
            "at": at,
            "changes": [
                f"Shot {i['shot_id']}: {i['change']}" if i.get("shot_id") else str(i["change"])
                for i in items
            ],
        }
        updates["agreed_changes"] = [*(meta.get("agreed_changes") or []), chosen_now][-50:]
        updates["notes_handled_through"] = plan["notes_through"]
        cur.execute(
            """
            UPDATE productions
            SET metadata_json = metadata_json || %s::jsonb, updated_at = NOW()
            WHERE production_id = %s
            """,
            (json.dumps(updates), production_id),
        )
        storage_audit.append(
            cur,
            "changes_agreed",
            production_id=production_id,
            detail={
                "title": production["title"],
                "plan_id": plan_id,
                "agreed_usd": applied["agreed_usd"],
                "changes": len(items),
                "skipped": len(applied["skipped"]),
            },
        )
    return applied

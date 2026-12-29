"""storage_shots.py: the scenes and shots of a production."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from . import storage_rows
from .settings import Settings
from .storage_core import _json_to_dict, get_connection
from .studio import comic
from .studio import production_records as pr

MAX_REVISIONS = 10


def replace_shot_plan(
    settings: Settings,
    production_id: str,
    raw_scenes: Any,
) -> dict[str, Any]:
    """Replace the whole scene and shot plan. Only before generation starts."""
    scenes = pr.parse_shot_plan(raw_scenes)
    with get_connection() as conn, conn.cursor() as cur:
        current = storage_rows.lock_production(cur, production_id)
        pr.check_plan_editable(current["status"])
        cur.execute("DELETE FROM production_scenes WHERE production_id = %s", (production_id,))
        for scene_row in pr.scene_rows(production_id, scenes):
            cur.execute(
                """
                    INSERT INTO production_scenes (
                        scene_id, production_id, ordinal, title, metadata_json
                    )
                    VALUES (%s, %s, %s, %s, %s::jsonb)
                    """,
                (*scene_row[:-1], json.dumps(scene_row[-1])),
            )
        for shot_row in pr.shot_rows(production_id, scenes):
            cur.execute(
                """
                    INSERT INTO production_shots (
                        shot_id, production_id, scene_id, ordinal, description, duration_s,
                        style, location, camera, dialogue, characters_json, metadata_json
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)
                    """,
                (*shot_row[:-2], json.dumps(shot_row[-2]), json.dumps(shot_row[-1])),
            )
        cur.execute(
            "UPDATE productions SET updated_at = NOW() WHERE production_id = %s",
            (production_id,),
        )
    return {
        "production_id": production_id,
        "scene_count": len(scenes),
        "shot_count": sum(len(scene.shots) for scene in scenes),
        "runtime_s": round(sum(shot.duration_s for scene in scenes for shot in scene.shots), 3),
        "warnings": pr.plan_warnings(scenes, current.get("target_runtime_s")),
    }


def write_shot_fields(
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
        **{key: meta.get(key) for key in comic.KEYS},
    }
    revision = {"at": at, "before": {key: before[key] for key in fields}}
    patch: dict[str, Any] = {
        "revisions": [*(meta.get("revisions") or []), revision][-MAX_REVISIONS:]
    }
    patch |= {key: fields[key] for key in ("narration", *comic.KEYS) if key in fields}
    if "description" in fields:
        patch["flow"] = {}  # how it opens and ends was planned for the old words
        if "panels" not in fields:
            patch["panels"] = []  # they show what the shot was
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


def edit_planned_shot(
    settings: Settings, production_id: str, shot_plan_id: str, fields: Mapping[str, Any], at: str
) -> None:
    """Change one shot of a plan that is not filmed yet; its files and takes stay with it."""
    with get_connection() as conn, conn.cursor() as cur:
        current = storage_rows.lock_production(cur, production_id)
        pr.check_plan_editable(current["status"])
        write_shot_fields(cur, production_id, shot_plan_id, fields, at)


def get_shot_plan(settings: Settings, production_id: str) -> list[dict[str, Any]]:
    """Return the ordered scenes of a production, each with its ordered shots."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT scene_id, ordinal, title, summary, metadata_json
                FROM production_scenes
                WHERE production_id = %s
                ORDER BY ordinal
                """,
            (production_id,),
        )
        scene_rows = cur.fetchall()
        cur.execute(
            storage_rows.q(
                """
                SELECT {cols} FROM production_shots
                WHERE production_id = %s
                ORDER BY scene_id, ordinal
                """,
                cols=storage_rows.SHOT_COLUMNS,
            ),
            (production_id,),
        )
        shot_rows = cur.fetchall()
    shots_by_scene: dict[str, list[dict[str, Any]]] = {}
    for row in shot_rows:
        shot = storage_rows.row_to_shot(row)
        shots_by_scene.setdefault(row[2], []).append(shot)
    return [
        {
            "id": pr.plan_id(row[0]),
            "ordinal": row[1],
            "title": row[2],
            "summary": row[3],
            "chapter": str(_json_to_dict(row[4]).get("chapter") or ""),
            "act": str(_json_to_dict(row[4]).get("act") or ""),
            "shots": sorted(shots_by_scene.get(row[0], []), key=lambda shot: shot["ordinal"]),
        }
        for row in scene_rows
    ]


def production_progress(settings: Settings, production_id: str) -> dict[str, Any]:
    """What has been made so far, as few small rows: the facts behind the status sheet.

    A shot carries its Creative QC verdict only until it is filmed again, or until the
    client selects a different take.
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) FROM production_scenes WHERE production_id = %s", (production_id,)
        )
        scenes = int(cur.fetchone()[0])
        cur.execute(
            """
                SELECT s.shot_id, s.status, s.duration_s,
                       CASE WHEN COALESCE(t.asset_id, s.metadata_json->'qc'->>'asset_id')
                                 = s.metadata_json->'qc'->>'asset_id'
                             AND NOT EXISTS (
                                SELECT 1 FROM production_assets a
                                WHERE a.shot_id = s.shot_id AND a.kind = 'video'
                                  AND a.created_at
                                      > (s.metadata_json->'qc'->>'at')::timestamptz
                             )
                            THEN s.metadata_json->'qc' END
                FROM production_shots s
                JOIN production_scenes c ON c.scene_id = s.scene_id
                LEFT JOIN production_takes t ON t.take_id = s.selected_take_id
                WHERE s.production_id = %s
                  AND COALESCE(s.metadata_json->>'left_out', '') <> 'true'
                ORDER BY c.ordinal, s.ordinal
                """,
            (production_id,),
        )
        shots = [
            {
                "id": pr.plan_id(row[0]),
                "status": row[1],
                "duration_s": row[2],
                "qc": _json_to_dict(row[3]),
            }
            for row in cur.fetchall()
        ]
        cur.execute(
            """
                SELECT metadata_json->>'subject', metadata_json->'art_review'
                FROM production_assets
                WHERE production_id = %s AND role IN ('character_ref', 'location_ref')
                  AND uri NOT LIKE 'purged://%%'
                  AND COALESCE(metadata_json->>'subject', '') <> ''
                  AND COALESCE(metadata_json->'art_review'->>'verdict', '') <> 'replaced'
                ORDER BY created_at, asset_id
                """,
            (production_id,),
        )
        references = {
            row[0]: {"subject": row[0], **_json_to_dict(row[1])} for row in cur.fetchall()
        }
        cur.execute(
            """
                SELECT role, COUNT(DISTINCT COALESCE(shot_id, asset_id))
                FROM production_assets
                WHERE production_id = %s AND uri NOT LIKE 'purged://%%'
                GROUP BY role
                """,
            (production_id,),
        )
        assets = {row[0]: int(row[1]) for row in cur.fetchall()}
    return {
        "scenes": scenes,
        "shots": shots,
        "references": list(references.values()),
        "assets": assets,
    }


def set_shot_status(settings: Settings, production_id: str, shot_plan_id: str, status: str) -> None:
    """Move one shot through planned, generating, generated or rejected.

    Leaving ``approved`` drops the chosen take, or the old clip would stay in the cut
    after a new one is made.
    """
    if status not in pr.SHOT_STATUSES:
        raise pr.ProductionError(f"shot status must be one of {', '.join(pr.SHOT_STATUSES)}")
    shot_id = pr.scoped_id(production_id, shot_plan_id)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                UPDATE production_shots SET
                    status = %s,
                    selected_take_id =
                        CASE WHEN %s::text = 'approved' THEN selected_take_id ELSE NULL END,
                    updated_at = NOW()
                WHERE production_id = %s AND shot_id = %s
                """,
            (status, status, production_id, shot_id),
        )
        if cur.rowcount != 1:
            raise LookupError("shot not found in this production")
        if status != "approved":
            cur.execute(
                """
                    UPDATE production_takes SET status = 'succeeded', updated_at = NOW()
                    WHERE production_id = %s AND shot_id = %s AND status = 'selected'
                    """,
                (production_id, shot_id),
            )


def merge_shot_metadata(
    settings: Settings, production_id: str, shot_plan_id: str, patch: dict[str, Any]
) -> None:
    """Merge ``patch`` into one shot's metadata (QC notes, regeneration feedback)."""
    shot_id = pr.scoped_id(production_id, shot_plan_id)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                UPDATE production_shots
                SET metadata_json = metadata_json || %s::jsonb, updated_at = NOW()
                WHERE production_id = %s AND shot_id = %s
                """,
            (json.dumps(patch if isinstance(patch, dict) else {}), production_id, shot_id),
        )
        if cur.rowcount != 1:
            raise LookupError("shot not found in this production")

"""storage_productions.py — theStudio production records (V015).

A production holds its brief and cost approval, an ordered shot plan
(scenes -> shots), the media assets made for it, and every generation attempt
("take") per shot. Validation and lifecycle rules live in the pure module
``studio/production_records.py``; this module only reads and writes rows.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from psycopg import sql

from . import idempotency, sample_mode, storage_audit, storage_paging, studio_files
from .orchestrator_metrics import record_production_transition
from .settings import Settings
from .storage_core import _json_to_dict, _json_to_list, _to_iso, get_connection
from .studio import production_records as pr

_PRODUCTION_COLUMNS = """
    production_id, project_id, mission_id, title, tier, status, target_runtime_s,
    brief_json, brief_locked_at, cost_estimate_usd, cost_cap_usd, cost_actual_usd,
    metadata_json, created_by, created_at, updated_at
"""

_SHOT_COLUMNS = """
    shot_id, production_id, scene_id, ordinal, description, duration_s, style,
    location, camera, dialogue, characters_json, status, selected_take_id,
    metadata_json, created_at, updated_at
"""

_ASSET_COLUMNS = """
    asset_id, production_id, shot_id, kind, role, uri, content_digest, mime_type,
    duration_s, width, height, provider, model, cost_usd, metadata_json, created_at
"""

_TAKE_COLUMNS = """
    take_id, production_id, shot_id, take_number, asset_id, provider, model, prompt,
    status, score, review_notes, cost_usd, metadata_json, created_at, updated_at
"""


def _q(template: str, **parts: str) -> sql.Composed:
    """Compose a query from fixed SQL fragments; values always go in as parameters."""
    return sql.SQL(template).format(**{key: sql.SQL(value) for key, value in parts.items()})


def _num(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    return float(value)


def _iso_or_none(value: Any) -> str | None:
    return None if value is None else _to_iso(value)


# ---------------------------------------------------------------------------
# Productions
# ---------------------------------------------------------------------------


def create_production(
    settings: Settings,
    *,
    title: str,
    tier: str = "short",
    brief: dict[str, Any] | None = None,
    project_id: str | None = None,
    mission_id: str | None = None,
    target_runtime_s: float | None = None,
    metadata: dict[str, Any] | None = None,
    production_id: str | None = None,
    answer_extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create a draft production. Raises ``ProductionError`` on bad input.

    ``answer_extra``: what the answer to the request holds besides the production. It is kept
    with the request's ``Idempotency-Key`` in the same transaction, so a request that is sent
    twice makes one production.
    """
    pid = pr.clean_id(production_id or pr.new_id("prod"), "production id")
    clean_title = pr.clean_text(title, pr.MAX_TITLE_LEN)
    if not clean_title:
        raise pr.ProductionError("a production needs a title")
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            _q(
                """
                INSERT INTO productions (
                    production_id, project_id, mission_id, title, tier, status,
                    target_runtime_s, brief_json, metadata_json, created_by
                )
                VALUES (%s, %s, %s, %s, %s, 'draft', %s, %s::jsonb, %s::jsonb, %s)
                RETURNING {cols}
                """,
                cols=_PRODUCTION_COLUMNS,
            ),
            (
                pid,
                project_id,
                mission_id,
                clean_title,
                pr.clean_tier(tier),
                target_runtime_s,
                json.dumps(brief if isinstance(brief, dict) else {}),
                json.dumps(metadata if isinstance(metadata, dict) else {}),
                storage_audit.acting_as(),
            ),
        )
        made = row_to_production(cur.fetchone())
        idempotency.keep_answer(cur, 201, {**made, **(answer_extra or {})}, pid)
    return made


def get_production(settings: Settings, production_id: str) -> dict[str, Any] | None:
    """Return one production, or ``None`` when it does not exist or is in the trash."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            _q(
                "SELECT {cols} FROM productions WHERE production_id = %s AND deleted_at IS NULL",
                cols=_PRODUCTION_COLUMNS,
            ),
            (production_id,),
        )
        row = cur.fetchone()
    return row_to_production(row) if row else None


# What a list needs to show, and what the operations views need to count. The brief, the
# reports and the conversation stay out: with them a long list is many megabytes.
_SUMMARY_COLUMNS = """
    production_id, title, tier, status, target_runtime_s, cost_cap_usd, cost_actual_usd,
    created_at, updated_at, metadata_json ? 'sample',
    CASE WHEN jsonb_typeof(metadata_json->'pipeline') = 'object'
         THEN LEFT(metadata_json->'pipeline'->>'status', 60) END,
    deleted_at, deleted_by
"""
MAX_PAGE = 200


@dataclass(frozen=True)
class Wanted:
    """Which productions a list is about."""

    # One status, or several with commas between them.
    status: str | None = None
    project_id: str | None = None
    # Words in the title or the logline, or the id.
    query: str = ""
    # The trash instead of the studio's productions.
    trash: bool = False

    def where(self) -> tuple[str, list[Any]]:
        """The SQL condition and its values."""
        clauses = ["deleted_at IS NOT NULL" if self.trash else "deleted_at IS NULL"]
        params: list[Any] = []
        if self.status:
            statuses = self.status.split(",")
            for status in statuses:
                if status not in pr.PRODUCTION_STATUSES:
                    raise pr.ProductionError(f"unknown production status: {status}")
            clauses.append("status = ANY(%s)")
            params.append(statuses)
        if self.project_id:
            clauses.append("project_id = %s")
            params.append(self.project_id)
        for word in self.query.split()[:10]:
            clauses.append(
                "(title ILIKE %s OR COALESCE(brief_json->>'logline', '') ILIKE %s "
                "OR production_id = %s)"
            )
            params += [storage_paging.like(word), storage_paging.like(word), word]
        return "WHERE " + " AND ".join(clauses), params


def _select_productions(
    cur: Any, wanted: Wanted, limit: int | None, cursor: str | None, summary: bool
) -> list[dict[str, Any]]:
    where, params = wanted.where()
    order = "deleted_at" if wanted.trash else "updated_at"
    if cursor:
        where += f" AND ({order}, production_id) < (%s, %s)"
        params += storage_paging.decode(cursor)
    cur.execute(
        _q(
            """
            SELECT {cols} FROM productions
            {where}
            ORDER BY {order} DESC, production_id DESC
            LIMIT %s
            """,
            cols=_SUMMARY_COLUMNS if summary else _PRODUCTION_COLUMNS,
            where=where,
            order=order,
        ),
        (*params, limit),
    )
    shape = row_to_summary if summary else row_to_production
    return [shape(row) for row in cur.fetchall()]


def list_productions(
    settings: Settings,
    *,
    status: str | None = None,
    project_id: str | None = None,
    limit: int | None = 50,
    cursor: str | None = None,
    summary: bool = False,
) -> list[dict[str, Any]]:
    """Productions, newest activity first, without the trash.

    ``limit=None`` returns all of them; ask for the ``summary`` then.
    """
    if limit is not None:
        limit = max(1, min(int(limit), MAX_PAGE))
    wanted = Wanted(status=status, project_id=project_id)
    with get_connection() as conn, conn.cursor() as cur:
        return _select_productions(cur, wanted, limit, cursor, summary)


def page_productions(
    settings: Settings,
    wanted: Wanted,
    *,
    limit: int = 50,
    cursor: str | None = None,
    summary: bool = False,
) -> dict[str, Any]:
    """One page, how many there are in all, and where the next page starts.

    ``total`` counts everything that fits what was asked; ``status_counts`` counts every
    production of the studio, whatever was asked.
    """
    limit = max(1, min(int(limit), MAX_PAGE))
    with get_connection() as conn, conn.cursor() as cur:
        rows = _select_productions(cur, wanted, limit + 1, cursor, summary)
        where, params = wanted.where()
        cur.execute(_q("SELECT COUNT(*) FROM productions {where}", where=where), params)
        total = int(cur.fetchone()[0])
        cur.execute(
            "SELECT status, COUNT(*) FROM productions WHERE deleted_at IS NULL GROUP BY status"
        )
        counts = {**dict.fromkeys(pr.PRODUCTION_STATUSES, 0), **dict(cur.fetchall())}
    page = rows[:limit]
    at = "deleted_at" if wanted.trash else "updated_at"
    more = len(rows) > limit
    return {
        "productions": page,
        "total": total,
        "status_counts": counts,
        "next_cursor": storage_paging.encode(page[-1][at], page[-1]["production_id"])
        if more
        else None,
    }


def production_ids(settings: Settings, *, status: str) -> list[str]:
    """The id of every production in one status, except those in the trash."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT production_id FROM productions WHERE status = %s AND deleted_at IS NULL "
            "ORDER BY production_id",
            (status,),
        )
        return [str(row[0]) for row in cur.fetchall()]


def _lock_production_row(cur: Any, production_id: str) -> dict[str, Any]:
    cur.execute(
        _q(
            "SELECT {cols} FROM productions WHERE production_id = %s AND deleted_at IS NULL "
            "FOR UPDATE",
            cols=_PRODUCTION_COLUMNS,
        ),
        (production_id,),
    )
    row = cur.fetchone()
    if not row:
        raise LookupError("production not found")
    return row_to_production(row)


FILM_APPROVED = "film_approved"


@dataclass(frozen=True)
class Decision:
    """A person's decision on a production, for the activity log."""

    action: str
    # The status the production had when they decided; None when it does not matter.
    made_in: str | None
    detail: dict[str, Any]


def _log(cur: Any, production: dict[str, Any], action: str, detail: dict[str, Any]) -> None:
    storage_audit.append(
        cur,
        action,
        production_id=production["production_id"],
        detail={"title": production["title"], **detail},
    )


def update_production(
    settings: Settings,
    production_id: str,
    *,
    title: str | None = None,
    status: str | None = None,
    mission_id: str | None = None,
    brief: dict[str, Any] | None = None,
    tier: str | None = None,
    target_runtime_s: float | None = None,
    metadata: dict[str, Any] | None = None,
    decision: Decision | None = None,
) -> dict[str, Any]:
    """Edit a production. Status moves follow ``PRODUCTION_TRANSITIONS``.

    Locking the brief goes through ``lock_production_brief``; a brief can only be
    edited while the production is a draft. ``delivered`` needs the approving review and its
    ``decision`` in the same call (``studio_render.record_review``). A ``decision`` is a
    person's: it goes into the activity log together with the change, and is refused when the
    production has moved on since it was looked at. Raises ``LookupError`` when missing.
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            current = _lock_production_row(cur, production_id)
            if decision is not None and decision.made_in not in {None, current["status"]}:
                raise pr.ProductionError(
                    f"the production is {current['status']} by now; look at it again first"
                )
            if status is not None:
                if status == "brief_locked" and current["status"] != "brief_locked":
                    raise pr.ProductionError("lock the brief with the lock endpoint")
                pr.check_transition(current["status"], status)
                if status == "delivered":
                    pr.check_delivery(metadata)
                    if decision is None or decision.action != FILM_APPROVED:
                        raise pr.ProductionError(pr.STEP_OWNED_STATUSES["delivered"])
                    sample_mode.check_delivery(current["metadata"])
                if status == "in_production" and (current.get("metadata") or {}).get("cost_hold"):
                    raise pr.ProductionError(
                        "the shot-list estimate passes the cap; approve it before production"
                    )
            if brief is not None and current["status"] != "draft":
                raise pr.ProductionError(
                    "the brief can only change while the production is a draft"
                )
            new_title = pr.clean_text(title, pr.MAX_TITLE_LEN) if title is not None else None
            if title is not None and not new_title:
                raise pr.ProductionError("a production needs a title")
            cur.execute(
                _q(
                    """
                UPDATE productions SET
                    title = COALESCE(%s, title),
                    status = COALESCE(%s, status),
                    mission_id = COALESCE(%s, mission_id),
                    brief_json = COALESCE(%s::jsonb, brief_json),
                    tier = COALESCE(%s, tier),
                    target_runtime_s = COALESCE(%s, target_runtime_s),
                    metadata_json = metadata_json || %s::jsonb,
                    brief_locked_at = CASE WHEN %s::text = 'draft' THEN NULL ELSE brief_locked_at END,
                    updated_at = NOW()
                WHERE production_id = %s
                RETURNING {cols}
                """,
                    cols=_PRODUCTION_COLUMNS,
                ),
                (
                    new_title,
                    status,
                    mission_id,
                    json.dumps(brief) if isinstance(brief, dict) else None,
                    pr.clean_tier(tier) if tier is not None else None,
                    target_runtime_s,
                    json.dumps(metadata if isinstance(metadata, dict) else {}),
                    status,
                    production_id,
                ),
            )
            row = cur.fetchone()
            if decision is not None:
                _log(cur, current, decision.action, decision.detail)
    if status is not None:
        record_production_transition(from_status=current["status"], to_status=status)
    return row_to_production(row)


def lock_production_brief(
    settings: Settings,
    production_id: str,
    *,
    cost_estimate_usd: float,
    cost_cap_usd: float,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The Producer's lock: brief plus approved estimate and spend cap, together."""
    estimate = pr.clean_money(cost_estimate_usd, "cost_estimate_usd")
    cap = pr.clean_money(cost_cap_usd, "cost_cap_usd")
    with get_connection() as conn, conn.cursor() as cur:
        current = _lock_production_row(cur, production_id)
        pr.check_brief_lock(
            current["status"],
            brief=current["brief"],
            cost_estimate_usd=estimate,
            cost_cap_usd=cap,
        )
        cur.execute(
            _q(
                """
                UPDATE productions SET
                    status = 'brief_locked',
                    brief_locked_at = NOW(),
                    cost_estimate_usd = %s,
                    cost_cap_usd = %s,
                    metadata_json = metadata_json || %s::jsonb,
                    updated_at = NOW()
                WHERE production_id = %s
                RETURNING {cols}
                """,
                cols=_PRODUCTION_COLUMNS,
            ),
            (
                estimate,
                cap,
                json.dumps(
                    {
                        **(metadata if isinstance(metadata, dict) else {}),
                        "brief_locked_by": storage_audit.acting_as(),
                    }
                ),
                production_id,
            ),
        )
        row = cur.fetchone()
        override = (metadata or {}).get("rights_override")
        if isinstance(override, dict):
            _log(cur, current, "rights_overridden", {"note": override.get("note")})
        _log(cur, current, "brief_locked", {"cap_usd": cap, "estimate_usd": estimate})
    record_production_transition(from_status=current["status"], to_status="brief_locked")
    return row_to_production(row)


def record_script_outcome(
    settings: Settings,
    production_id: str,
    *,
    estimate_usd: float | None,
    metadata: dict[str, Any],
    hold: dict[str, Any] | None,
) -> dict[str, Any]:
    """Store the Story department's result on a locked production.

    ``estimate_usd`` replaces the lock-time estimate with the shot-list one.
    ``hold`` is the Line Producer's stop when that estimate passes the cap; it
    stays on the production until ``approve_estimate`` clears it. A ``None`` hold
    clears any earlier one.
    """
    estimate = (
        pr.clean_money(estimate_usd, "cost_estimate_usd") if estimate_usd is not None else None
    )
    with get_connection() as conn, conn.cursor() as cur:
        current = _lock_production_row(cur, production_id)
        if current["status"] != "brief_locked":
            raise pr.ProductionError("the script is written after the brief locks")
        cur.execute(
            _q(
                """
                UPDATE productions SET
                    cost_estimate_usd = COALESCE(%s, cost_estimate_usd),
                    metadata_json = (metadata_json - 'cost_hold') || %s::jsonb,
                    updated_at = NOW()
                WHERE production_id = %s
                RETURNING {cols}
                """,
                cols=_PRODUCTION_COLUMNS,
            ),
            (
                estimate,
                json.dumps({**metadata, **({"cost_hold": hold} if hold else {})}),
                production_id,
            ),
        )
        row = cur.fetchone()
    return row_to_production(row)


def approve_estimate(
    settings: Settings,
    production_id: str,
    *,
    cost_cap_usd: float,
) -> dict[str, Any]:
    """Approve a higher cap: for a shot list that costs more, or a shoot that hit the cap.

    Before the shoot this clears the Line Producer's hold, so the cap must cover the
    estimate. In production there is no hold; the new cap must be above the current one.
    """
    cap = pr.clean_money(cost_cap_usd, "cost_cap_usd")
    with get_connection() as conn, conn.cursor() as cur:
        current = _lock_production_row(cur, production_id)
        hold = (current.get("metadata") or {}).get("cost_hold")
        previous = current.get("cost_cap_usd")
        if isinstance(hold, dict):
            needed = float(hold.get("estimate_usd") or 0)
            if cap is None or cap < needed:
                raise pr.ProductionError(f"the new cap must cover the ${needed:,.2f} estimate")
        elif current["status"] == "in_production":
            needed = float(current.get("cost_estimate_usd") or 0)
            if cap is None or previous is None or cap <= float(previous):
                raise pr.ProductionError(
                    f"the new cap must be above the current ${float(previous or 0):,.2f}"
                )
        else:
            raise pr.ProductionError("there is no estimate waiting for approval")
        approval = {
            "estimate_usd": needed,
            "previous_cap_usd": previous,
            "cost_cap_usd": cap,
            "approved_by": storage_audit.acting_as(),
        }
        cur.execute(
            _q(
                """
                UPDATE productions SET
                    cost_cap_usd = %s,
                    metadata_json = (metadata_json - 'cost_hold') || %s::jsonb,
                    updated_at = NOW()
                WHERE production_id = %s
                RETURNING {cols}
                """,
                cols=_PRODUCTION_COLUMNS,
            ),
            (cap, json.dumps({"estimate_approval": approval}), production_id),
        )
        row = cur.fetchone()
        _log(
            cur,
            current,
            "cap_approved",
            {"cap_usd": cap, "previous_cap_usd": previous, "estimate_usd": needed},
        )
    return row_to_production(row)


# ---------------------------------------------------------------------------
# Shot plan
# ---------------------------------------------------------------------------


def replace_shot_plan(
    settings: Settings,
    production_id: str,
    raw_scenes: Any,
) -> dict[str, Any]:
    """Replace the whole scene and shot plan. Only before generation starts."""
    scenes = pr.parse_shot_plan(raw_scenes)
    with get_connection() as conn, conn.cursor() as cur:
        current = _lock_production_row(cur, production_id)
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
            _q(
                """
                SELECT {cols} FROM production_shots
                WHERE production_id = %s
                ORDER BY scene_id, ordinal
                """,
                cols=_SHOT_COLUMNS,
            ),
            (production_id,),
        )
        shot_rows = cur.fetchall()
    shots_by_scene: dict[str, list[dict[str, Any]]] = {}
    for row in shot_rows:
        shot = row_to_shot(row)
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


# ---------------------------------------------------------------------------
# Assets and takes
# ---------------------------------------------------------------------------


def _shot_in_production(cur: Any, production_id: str, shot_id: str) -> None:
    cur.execute(
        "SELECT 1 FROM production_shots WHERE production_id = %s AND shot_id = %s",
        (production_id, shot_id),
    )
    if not cur.fetchone():
        raise LookupError("shot not found in this production")


def _asset_in_production(cur: Any, production_id: str, asset_id: str | None) -> None:
    if not asset_id:
        return
    cur.execute(
        "SELECT 1 FROM production_assets WHERE production_id = %s AND asset_id = %s",
        (production_id, asset_id),
    )
    if not cur.fetchone():
        raise LookupError("asset not found in this production")


def _charge(cur: Any, current: dict[str, Any], production_id: str, cost: float) -> None:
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


def _charge_reserved(cur: Any, production_id: str, cost: float) -> None:
    if cost > 0:
        cur.execute(
            """
            UPDATE productions
            SET cost_actual_usd = cost_actual_usd + %s, updated_at = NOW()
            WHERE production_id = %s
            """,
            (cost, production_id),
        )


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


def record_asset(
    settings: Settings,
    production_id: str,
    *,
    kind: str,
    uri: str,
    role: str = "clip",
    shot_plan_id: str | None = None,
    content_digest: str | None = None,
    mime_type: str | None = None,
    duration_s: float | None = None,
    width: int | None = None,
    height: int | None = None,
    provider: str | None = None,
    model: str | None = None,
    cost_usd: float | None = None,
    metadata: dict[str, Any] | None = None,
    reservation_id: str | None = None,
) -> dict[str, Any]:
    """Record an asset and charge its cost against the production's cap.

    With a ``reservation_id`` the cost was reserved before the job ran
    (``storage_spend.reserve``): the reservation settles in this transaction and
    the actual cost is charged even if it slightly overruns the reservation,
    because the money is already spent.
    """
    safe_kind = pr.check_asset_kind(kind)
    safe_uri = pr.check_asset_uri(uri)
    cost = pr.clean_money(cost_usd, "cost_usd") or 0.0
    shot_id = pr.scoped_id(production_id, shot_plan_id) if shot_plan_id else None
    with get_connection() as conn, conn.cursor() as cur:
        current = _lock_production_row(cur, production_id)
        sample_mode.check_asset(sample_mode.is_sample(current["metadata"]), provider)
        if shot_id:
            _shot_in_production(cur, production_id, shot_id)
        studio_files.check_not_deleted(cur, production_id, safe_uri)
        if reservation_id:
            from .storage_spend import settle_in_transaction

            settle_in_transaction(cur, production_id, reservation_id, cost)
            _charge_reserved(cur, production_id, cost)
        else:
            _charge(cur, current, production_id, cost)
        cur.execute(
            _q(
                """
                INSERT INTO production_assets (
                    asset_id, production_id, shot_id, kind, role, uri, content_digest,
                    mime_type, duration_s, width, height, provider, model, cost_usd, metadata_json
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                RETURNING {cols}
                """,
                cols=_ASSET_COLUMNS,
            ),
            (
                pr.new_id("asset"),
                production_id,
                shot_id,
                safe_kind,
                pr.clean_text(role, 60) or "clip",
                safe_uri,
                content_digest,
                mime_type,
                duration_s,
                width,
                height,
                provider,
                model,
                cost,
                json.dumps(metadata if isinstance(metadata, dict) else {}),
            ),
        )
        row = cur.fetchone()
    return row_to_asset(row)


def _not_in_trash(table: str) -> str:
    """For reads by a production's id that do not read the production itself."""
    return (
        # The table is a name written in this code, never one from a request.
        f"NOT EXISTS (SELECT 1 FROM productions gone WHERE gone.production_id = "  # nosec B608
        f"{table}.production_id AND gone.deleted_at IS NOT NULL)"
    )


def _asset_filter(production_id: str, kind: str | None) -> tuple[str, list[Any]]:
    where = f"WHERE production_id = %s AND {_not_in_trash('production_assets')}"
    if not kind:
        return where, [production_id]
    return f"{where} AND kind = %s", [production_id, pr.check_asset_kind(kind)]


def _select_assets(
    cur: Any, production_id: str, kind: str | None, limit: int | None, cursor: str | None
) -> list[dict[str, Any]]:
    where, params = _asset_filter(production_id, kind)
    if cursor:
        where += " AND (created_at, asset_id) < (%s, %s)"
        params += storage_paging.decode(cursor)
    cur.execute(
        _q(
            """
            SELECT {cols} FROM production_assets
            {where}
            ORDER BY created_at DESC, asset_id DESC
            LIMIT %s
            """,
            cols=_ASSET_COLUMNS,
            where=where,
        ),
        (*params, limit),
    )
    return [row_to_asset(row) for row in cur.fetchall()]


def list_assets(
    settings: Settings,
    production_id: str,
    *,
    kind: str | None = None,
    limit: int | None = 200,
) -> list[dict[str, Any]]:
    """List a production's assets, newest first, optionally of one kind.

    ``limit=None`` returns all of them. The steps that shoot, review and render need
    that: with a limit, the oldest clips of a long film would silently drop out.
    """
    if limit is not None:
        limit = max(1, min(int(limit), 5000))
    with get_connection() as conn, conn.cursor() as cur:
        return _select_assets(cur, production_id, kind, limit, None)


def page_assets(
    settings: Settings,
    production_id: str,
    *,
    kind: str | None = None,
    limit: int = 200,
    cursor: str | None = None,
) -> dict[str, Any]:
    """One page of a production's assets, how many there are, and where the next one starts."""
    limit = max(1, min(int(limit), 1000))
    with get_connection() as conn, conn.cursor() as cur:
        rows = _select_assets(cur, production_id, kind, limit + 1, cursor)
        where, params = _asset_filter(production_id, kind)
        cur.execute(_q("SELECT COUNT(*) FROM production_assets {where}", where=where), params)
        total = int(cur.fetchone()[0])
    page = rows[:limit]
    more = len(rows) > limit
    return {
        "assets": page,
        "total": total,
        "next_cursor": storage_paging.encode(page[-1]["created_at"], page[-1]["asset_id"])
        if more
        else None,
    }


def get_asset(settings: Settings, production_id: str, asset_id: str) -> dict[str, Any] | None:
    """One of a production's assets."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            _q(
                "SELECT {cols} FROM production_assets {where} AND asset_id = %s",
                cols=_ASSET_COLUMNS,
                where=_asset_filter(production_id, None)[0],
            ),
            (production_id, asset_id),
        )
        row = cur.fetchone()
    return row_to_asset(row) if row else None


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
        current = _lock_production_row(cur, production_id)
        if current["status"] in {"delivered", "cancelled"}:
            raise pr.ProductionError(f"the production is {current['status']}")
        _shot_in_production(cur, production_id, shot_id)
        _asset_in_production(cur, production_id, asset_id)
        _charge(cur, current, production_id, cost)
        cur.execute(
            "SELECT COALESCE(MAX(take_number), 0) + 1 FROM production_takes WHERE shot_id = %s",
            (shot_id,),
        )
        take_number = int(cur.fetchone()[0])
        cur.execute(
            _q(
                """
                INSERT INTO production_takes (
                    take_id, production_id, shot_id, take_number, asset_id, provider, model,
                    prompt, status, cost_usd, metadata_json
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                RETURNING {cols}
                """,
                cols=_TAKE_COLUMNS,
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
    return row_to_take(row)


def list_takes(settings: Settings, production_id: str, shot_plan_id: str) -> list[dict[str, Any]]:
    """List every take of one shot in take order."""
    shot_id = pr.scoped_id(production_id, shot_plan_id)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            _q(
                """
                SELECT {cols} FROM production_takes
                WHERE production_id = %s AND shot_id = %s AND {seen}
                ORDER BY take_number
                """,
                cols=_TAKE_COLUMNS,
                seen=_not_in_trash("production_takes"),
            ),
            (production_id, shot_id),
        )
        rows = cur.fetchall()
    return [row_to_take(row) for row in rows]


def list_production_takes(settings: Settings, production_id: str) -> list[dict[str, Any]]:
    """Every take of a production, shot by shot (the storage policy reads them all)."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            _q(
                """
                SELECT {cols} FROM production_takes
                WHERE production_id = %s
                ORDER BY shot_id, take_number
                """,
                cols=_TAKE_COLUMNS,
            ),
            (production_id,),
        )
        rows = cur.fetchall()
    return [row_to_take(row) for row in rows]


def merge_asset_metadata(
    settings: Settings, production_id: str, asset_id: str, patch: dict[str, Any]
) -> None:
    """Merge ``patch`` into one asset's metadata (the Art Reviewer's verdict)."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                UPDATE production_assets
                SET metadata_json = metadata_json || %s::jsonb
                WHERE production_id = %s AND asset_id = %s
                """,
            (json.dumps(patch), production_id, asset_id),
        )
        if cur.rowcount != 1:
            raise LookupError("asset not found in this production")


def mark_asset_purged(
    settings: Settings, production_id: str, asset_id: str, *, reason: str, purged_at: str
) -> None:
    """Record that an asset's file was deleted under the storage policy (build-out PR 12b).

    The row stays for the spend history and provenance; its uri says it is gone.
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                UPDATE production_assets
                SET uri = 'purged://' || asset_id,
                    metadata_json = metadata_json || %s::jsonb
                WHERE production_id = %s AND asset_id = %s AND uri LIKE 's3://%%'
                """,
            (
                json.dumps({"purged_at": purged_at, "purge_reason": reason[:200]}),
                production_id,
                asset_id,
            ),
        )


def list_reference_assets(
    settings: Settings,
    *,
    series: str = "",
    exclude_production_id: str | None = None,
    limit: int = 500,
) -> list[dict[str, Any]]:
    """Stored character and location references across productions, newest first.

    With ``series`` only productions of that series count (recurring characters).
    Each row carries its production's title and series.
    """
    params = (
        series,
        series,
        exclude_production_id,
        exclude_production_id,
        exclude_production_id,
        max(1, min(int(limit), 2000)),
    )
    cols = ", ".join(f"a.{c.strip()}" for c in _ASSET_COLUMNS.split(",") if c.strip())
    query = _q(
        """
        SELECT {cols}, p.title, p.brief_json->>'series' FROM production_assets a
        JOIN productions p ON p.production_id = a.production_id
        WHERE a.role IN ('character_ref', 'location_ref') AND a.uri LIKE 's3://%%'
          AND p.deleted_at IS NULL
          AND COALESCE(a.metadata_json->'art_review'->>'verdict', '') <> 'replaced'
          AND (%s = '' OR lower(p.brief_json->>'series') = lower(%s))
          AND (%s::text IS NULL OR (
            a.production_id <> %s
            -- A sample film's test patterns never become a real film's references.
            AND (p.metadata_json ? 'sample') = COALESCE(
                (SELECT o.metadata_json ? 'sample' FROM productions o WHERE o.production_id = %s),
                false)
          ))
        ORDER BY a.created_at DESC LIMIT %s
        """,
        cols=cols,
    )
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(query, params)
        rows = cur.fetchall()
    found = []
    for row in rows:
        asset = row_to_asset(row[:-2])
        asset["production_title"] = row[-2]
        asset["series"] = row[-1] or ""
        found.append(asset)
    return found


def series_style_guide(
    settings: Settings, series: str, exclude_production_id: str
) -> dict[str, Any] | None:
    """The newest style guide of an earlier production in ``series``, if any."""
    if not series.strip():
        return None
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT metadata_json->'direction'->'style_guide' FROM productions
                WHERE lower(brief_json->>'series') = lower(%s) AND production_id <> %s
                  AND deleted_at IS NULL
                  AND jsonb_typeof(metadata_json->'direction'->'style_guide') = 'object'
                  AND (metadata_json ? 'sample') = COALESCE(
                      (SELECT o.metadata_json ? 'sample' FROM productions o
                       WHERE o.production_id = %s), false)
                ORDER BY created_at DESC LIMIT 1
                """,
            (series.strip(), exclude_production_id, exclude_production_id),
        )
        row = cur.fetchone()
    return row[0] if row and isinstance(row[0], dict) else None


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
        _lock_production_row(cur, production_id)
        cur.execute(
            _q(
                """
                SELECT {cols} FROM production_takes
                WHERE production_id = %s AND take_id = %s
                FOR UPDATE
                """,
                cols=_TAKE_COLUMNS,
            ),
            (production_id, take_id),
        )
        existing = cur.fetchone()
        if not existing:
            raise LookupError("take not found in this production")
        take = row_to_take(existing)
        _asset_in_production(cur, production_id, asset_id)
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
            _q(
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
                cols=_TAKE_COLUMNS,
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
    return row_to_take(row)


# ---------------------------------------------------------------------------
# Row mappers
# ---------------------------------------------------------------------------


def row_to_production(row: Any) -> dict[str, Any]:
    """Map a ``productions`` row to the API shape, with the remaining budget."""
    cap = _num(row[10])
    actual = _num(row[11]) or 0.0
    return {
        "production_id": row[0],
        "project_id": row[1],
        "mission_id": row[2],
        "title": row[3],
        "tier": row[4],
        "status": row[5],
        "target_runtime_s": _num(row[6]),
        "brief": _json_to_dict(row[7]),
        "brief_locked_at": _iso_or_none(row[8]),
        "cost_estimate_usd": _num(row[9]),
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
        "target_runtime_s": _num(row[4]),
        "cost_cap_usd": _num(row[5]),
        "cost_actual_usd": _num(row[6]) or 0.0,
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
        "duration_s": _num(row[5]),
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
        "duration_s": _num(row[8]),
        "width": row[9],
        "height": row[10],
        "provider": row[11],
        "model": row[12],
        "cost_usd": _num(row[13]) or 0.0,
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
        "score": _num(row[9]),
        "review_notes": row[10],
        "cost_usd": _num(row[11]) or 0.0,
        "metadata": _json_to_dict(row[12]),
        "created_at": _to_iso(row[13]),
        "updated_at": _to_iso(row[14]),
    }

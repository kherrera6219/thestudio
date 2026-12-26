"""storage_productions.py — theStudio production records (V015).

A production holds its brief and cost approval, an ordered shot plan
(scenes -> shots), the media assets made for it, and every generation attempt
("take") per shot. Validation and lifecycle rules live in the pure module
``studio/production_records.py``; this module only reads and writes rows.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from . import idempotency, sample_mode, storage_audit, storage_paging, storage_rows
from .orchestrator_metrics import record_production_transition
from .settings import Settings
from .storage_core import get_connection
from .studio import production_records as pr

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
            storage_rows.q(
                """
                INSERT INTO productions (
                    production_id, project_id, mission_id, title, tier, status,
                    target_runtime_s, brief_json, metadata_json, created_by
                )
                VALUES (%s, %s, %s, %s, %s, 'draft', %s, %s::jsonb, %s::jsonb, %s)
                RETURNING {cols}
                """,
                cols=storage_rows.PRODUCTION_COLUMNS,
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
        made = storage_rows.row_to_production(cur.fetchone())
        idempotency.keep_answer(cur, 201, {**made, **(answer_extra or {})}, pid)
    return made


def get_production(settings: Settings, production_id: str) -> dict[str, Any] | None:
    """Return one production, or ``None`` when it does not exist or is in the trash."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            storage_rows.q(
                "SELECT {cols} FROM productions WHERE production_id = %s AND deleted_at IS NULL",
                cols=storage_rows.PRODUCTION_COLUMNS,
            ),
            (production_id,),
        )
        row = cur.fetchone()
    return storage_rows.row_to_production(row) if row else None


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
        storage_rows.q(
            """
            SELECT {cols} FROM productions
            {where}
            ORDER BY {order} DESC, production_id DESC
            LIMIT %s
            """,
            cols=_SUMMARY_COLUMNS if summary else storage_rows.PRODUCTION_COLUMNS,
            where=where,
            order=order,
        ),
        (*params, limit),
    )
    shape = storage_rows.row_to_summary if summary else storage_rows.row_to_production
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
        cur.execute(storage_rows.q("SELECT COUNT(*) FROM productions {where}", where=where), params)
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
            current = storage_rows.lock_production(cur, production_id)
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
                storage_rows.q(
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
                    cols=storage_rows.PRODUCTION_COLUMNS,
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
    return storage_rows.row_to_production(row)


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
        current = storage_rows.lock_production(cur, production_id)
        pr.check_brief_lock(
            current["status"],
            brief=current["brief"],
            cost_estimate_usd=estimate,
            cost_cap_usd=cap,
        )
        cur.execute(
            storage_rows.q(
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
                cols=storage_rows.PRODUCTION_COLUMNS,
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
    return storage_rows.row_to_production(row)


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
        current = storage_rows.lock_production(cur, production_id)
        if current["status"] != "brief_locked":
            raise pr.ProductionError("the script is written after the brief locks")
        cur.execute(
            storage_rows.q(
                """
                UPDATE productions SET
                    cost_estimate_usd = COALESCE(%s, cost_estimate_usd),
                    metadata_json = (metadata_json - 'cost_hold') || %s::jsonb,
                    updated_at = NOW()
                WHERE production_id = %s
                RETURNING {cols}
                """,
                cols=storage_rows.PRODUCTION_COLUMNS,
            ),
            (
                estimate,
                json.dumps({**metadata, **({"cost_hold": hold} if hold else {})}),
                production_id,
            ),
        )
        row = cur.fetchone()
    return storage_rows.row_to_production(row)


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
        current = storage_rows.lock_production(cur, production_id)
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
            storage_rows.q(
                """
                UPDATE productions SET
                    cost_cap_usd = %s,
                    metadata_json = (metadata_json - 'cost_hold') || %s::jsonb,
                    updated_at = NOW()
                WHERE production_id = %s
                RETURNING {cols}
                """,
                cols=storage_rows.PRODUCTION_COLUMNS,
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
    return storage_rows.row_to_production(row)

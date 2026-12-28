"""studio_fix_plan.py: what pressing "Carry on" makes, why, and what it costs.

A run that stopped for a person films every shot without a good clip again. The plan names
those shots with what was wrong, what the new take is told, and its price, next to what is
left under the caps. Nothing is changed or paid here.
"""

from __future__ import annotations

import asyncio
import functools
import math
from typing import Any

from . import storage_assets, storage_shots, storage_spend, studio_changes, studio_intake
from . import storage_productions as sp
from .studio import shoot as rules
from .studio.direction import directed_brief
from .studio.media_providers import MediaProviderRegistry


def _why(shot: dict[str, Any], misshapen: bool, decision: str) -> tuple[str, list[str]]:
    """In one word why the shot is filmed, and what the reviewers found."""
    metadata = shot.get("metadata") or {}
    review = metadata.get("qc") or {}
    issues = [str(i) for i in review.get("issues") or []]
    if misshapen:
        return "shape", issues
    if metadata.get("qc_feedback"):
        return "review", issues
    if shot.get("status") == "rejected":
        return "refused", [decision] if decision else []
    return "new", []


async def fix_plan(
    settings: Any, production_id: str, registry: MediaProviderRegistry
) -> dict[str, Any]:
    production = await asyncio.to_thread(sp.get_production, settings, production_id)
    if production is None:
        raise LookupError("production not found")
    plan = await asyncio.to_thread(storage_shots.get_shot_plan, settings, production_id)
    assets = await asyncio.to_thread(
        storage_assets.list_assets, settings, production_id, limit=None
    )
    wide = rules.wrong_shape(
        plan, assets, rules.aspect_ratio(production), statuses=rules.FILMED | {"rejected"}
    )
    misshapen = {str(s["id"]) for s in wide}
    again = [
        *rules.shots_to_generate(plan),
        *rules.rejected_shots(plan),
        *(s for s in wide if s.get("status") in rules.FILMED),
    ]
    order = [str(s["id"]) for scene in plan for s in scene.get("shots") or []]
    again.sort(key=lambda s: order.index(str(s["id"])))
    metadata = production.get("metadata") or {}
    reasons = {
        str(d.get("shot_id")): str(d.get("reason") or "")
        for part in ("shoot", "qc")
        for d in (metadata.get(part) or {}).get("decisions") or []
    }
    pricer = studio_changes._Pricer(registry, production, plan, directed_brief(production))
    rates = studio_intake.studio_rates()
    shots: list[dict[str, Any]] = []
    for shot in again:
        sid = str(shot["id"])
        reason, issues = _why(shot, sid in misshapen, reasons.get(sid, ""))
        shots.append(
            {
                "shot_id": sid,
                "description": str(shot.get("description") or ""),
                "reason": reason,
                "issues": issues,
                "fix": str((shot.get("metadata") or {}).get("qc_feedback") or ""),
                # The clip, its sound, the rights check of its order and its review.
                "usd": round(
                    pricer.shot(shot)
                    + rates.llm_per_shot
                    + rates.qc_per_second * float(shot.get("duration_s") or 0),
                    2,
                ),
            }
        )
    total = round(sum(float(s["usd"]) for s in shots), 2)
    budget = await asyncio.to_thread(
        functools.partial(storage_spend.production_budget, settings, production_id)
    )
    left, month = budget["left_usd"], budget["monthly_left_usd"]
    notes = metadata.get("dailies") or {}
    return {
        "production_id": production_id,
        "shots": shots,
        "total_usd": total,
        "left_usd": left,
        "monthly_left_usd": month,
        # With a fifth on top, for takes that need another try.
        "suggested_cap_usd": _cap(budget["cost_cap_usd"], left, total),
        "summary": str(notes.get("summary") or ""),
        "between_shots": list(notes.get("between_shots") or []),
        "film_notes": list(notes.get("film_notes") or []),
        "draft": metadata.get("draft"),
    }


def _cap(cap: float | None, left: float | None, total: float) -> float | None:
    """The cap that fits the plan; None when the one there is fits, or when there is none."""
    needed = total * 1.2
    if cap is None or left is None or not total or needed <= left:
        return None
    return float(math.ceil(cap - left + needed))

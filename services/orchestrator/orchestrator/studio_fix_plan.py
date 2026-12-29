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

from . import (
    storage_assets,
    storage_shots,
    storage_spend,
    studio_changes,
    studio_generation,
    studio_intake,
)
from . import storage_productions as sp
from .studio import cost, retakes
from .studio import shoot as rules
from .studio.direction import directed_brief
from .studio.media_providers import MediaProviderRegistry, ProviderMissing


def _why(shot: dict[str, Any], misshapen: bool, decision: str) -> tuple[str, list[str]]:
    """In one word why the shot is filmed, and what the reviewers found."""
    metadata = shot.get("metadata") or {}
    if (retakes.current(shot) or {}).get("by") == "client":
        return "client", [str(i) for i in (metadata.get("qc") or {}).get("issues") or []]
    review = metadata.get("qc") or {}
    issues = [str(i) for i in review.get("issues") or []]
    if misshapen:
        return "shape", issues
    if metadata.get("qc_feedback"):
        return "review", issues
    if shot.get("status") == "rejected":
        return "refused", [decision] if decision else []
    return "new", []


def _told(shot: dict[str, Any]) -> dict[str, Any]:
    """Why there is a new take, what in the last one stays, and what is done about the rest."""
    metadata = shot.get("metadata") or {}
    order = retakes.current(shot) or {}
    has_clip = bool((metadata.get("qc") or {}).get("asset_id") or order.get("asset_id"))
    return {
        "why": str(order.get("why") or ""),
        "fix": str(order.get("fix") or metadata.get("qc_feedback") or ""),
        "keep": str(order.get("keep") or ""),
        "method": str(order.get("method") or retakes.REFILM),
        "note": str(metadata.get(retakes.CLIENT_NOTE) or ""),
        "has_clip": has_clip,
    }


def _price(pricer: Any, rates: cost.Rates, shot: dict[str, Any]) -> float:
    """The clip, its sound, the rights check of its order and its review."""
    seconds = float(shot.get("duration_s") or 0)
    return float(pricer.shot(shot) + rates.llm_per_shot + rates.qc_per_second * seconds)


async def money_for(
    settings: Any,
    production: dict[str, Any],
    vault: dict[str, str],
    registry: MediaProviderRegistry | None,
    shots: list[dict[str, Any]],
) -> bool:
    """Whether what is left under the caps pays for new takes of ``shots`` and their reviews.

    Asked before the first new take, so that the money does not run out between two of them.
    """
    try:
        registry = registry or studio_generation.registry_for(vault)
    except ProviderMissing:
        return True  # the shoot says that the key is missing
    production_id = str(production["production_id"])
    plan = await asyncio.to_thread(storage_shots.get_shot_plan, settings, production_id)
    pricer = studio_changes._Pricer(registry, production, plan, directed_brief(production))
    rates = studio_intake.studio_rates()
    needed = sum(_price(pricer, rates, shot) for shot in shots)
    budget = await asyncio.to_thread(
        functools.partial(storage_spend.production_budget, settings, production_id)
    )
    return all(
        left is None or needed <= left for left in (budget["left_usd"], budget["monthly_left_usd"])
    )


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
                **_told(shot),
                "usd": round(_price(pricer, rates, shot), 2),
            }
        )
    # Shots waiting only for a cap or a first take fail less often than every time, but the
    # reviewers watch the whole draft together as soon as one does.
    reviews = cost.DRAFT_REVIEW_USD if shots and rates.llm_flat else 0.0
    cuts = max(0, sum(1 for s in wide if not rules.left_out(s)) - 1)
    reviews += cost.cuts_cost(min(cuts, 2 * len(shots)), rates)
    stay = [s for scene in plan for s in scene.get("shots") or [] if not rules.left_out(s)]
    # The effects of the shots listed here are in their own prices.
    quiet = max(0, len(stay) - len(shots)) if pricer.effects(1.0) else 0
    cut_before = any(a["kind"] == "master" for a in assets)
    after = 0.0 if cut_before else cost.finishing_cost(stay, rates, sounds=quiet)
    total = round(sum(float(s["usd"]) for s in shots) + reviews + after, 2)
    budget = await asyncio.to_thread(
        functools.partial(storage_spend.production_budget, settings, production_id)
    )
    left, month = budget["left_usd"], budget["monthly_left_usd"]
    notes = metadata.get("dailies") or {}
    return {
        "production_id": production_id,
        "shots": shots,
        "reviews_usd": reviews,
        "finishing_usd": after,
        "total_usd": total,
        "left_usd": left,
        "monthly_left_usd": month,
        # With a fifth on top, for takes that need another try.
        "suggested_cap_usd": _cap(budget["cost_cap_usd"], left, total),
        "summary": str(notes.get("summary") or ""),
        "between_shots": list(notes.get("between_shots") or []),
        "film_notes": list(notes.get("film_notes") or []),
        "compare_problem": str(notes.get("reason") or ""),
        "draft": metadata.get("draft"),
        "client_note": str((metadata.get(retakes.CLIENT_NOTE) or {}).get("text") or ""),
        "left_out": [
            {"shot_id": str(s["id"]), "description": str(s.get("description") or "")}
            for scene in plan
            for s in scene.get("shots") or []
            if rules.left_out(s)
        ],
    }


def _cap(cap: float | None, left: float | None, total: float) -> float | None:
    """The cap that fits the plan; None when the one there is fits, or when there is none."""
    needed = total * 1.2
    if cap is None or left is None or not total or needed <= left:
        return None
    return float(math.ceil(cap - left + needed))

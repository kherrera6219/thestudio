"""studio_plan.py: a locked production's shot plan, stored together with its price.

The writers' script and a person's own edits end here. Whatever changed the plan, it gets a
new estimate, the production waits for a person when that passes the cap, and the storyboard
follows the shots: a frame stays drawn while its shot still asks for the same picture.
"""

from __future__ import annotations

import asyncio
import functools
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from . import storage_productions as sp
from . import storage_shots, studio_intake
from .studio import activity, board, rights
from .studio import production_records as pr
from .studio import script as sc
from .studio.brief import screen_text_for_rights
from .studio.direction import directed_brief
from .studio.shots import Scene


class PlanFlagged(pr.ProductionError):
    """Legal found a real person or protected material in what was written."""


def _script_of(production: Mapping[str, Any]) -> dict[str, Any]:
    return dict((production.get("metadata") or {}).get("script") or {})


def settle(
    settings: Any,
    production: dict[str, Any],
    scenes: list[Scene],
    record: dict[str, Any],
) -> dict[str, Any]:
    """Price the stored plan ``scenes``, keep ``record`` with it and hold it over the cap.

    Returns the record that was stored, with ``cost_hold``.
    """
    brief = directed_brief(production)
    estimate = sc.reestimate(scenes, brief, studio_intake.studio_rates())
    cap = production.get("cost_cap_usd")
    hold = None
    if sc.over_cap(estimate.total_usd, cap):
        hold = {"estimate_usd": estimate.total_usd, "cost_cap_usd": cap}
    stored = {
        **record,
        "status": "needs_approval" if hold else "ready",
        "storyboard": sc.keep_drawn(
            sc.storyboard_frames(scenes, brief), _script_of(production).get("storyboard")
        ),
        "estimate": {
            "basis": "shot_list",
            "total_usd": estimate.total_usd,
            "lines": estimate.lines,
            "shots": estimate.shots,
            "runtime_s": estimate.runtime_s,
        },
    }
    sp.record_script_outcome(
        settings,
        production["production_id"],
        estimate_usd=estimate.total_usd,
        metadata={"script": stored},
        hold=hold,
    )
    return {**stored, "cost_hold": hold}


async def _legal(text: str, content_type: str) -> rights.RightsReview:
    review = await studio_intake.review_text_rights(
        text,
        digest=rights.text_digest(text),
        phrase_flags=screen_text_for_rights(text, subject="text"),
        call_context="studio shot rights review",
        content_type=content_type,
    )
    if review.flags or review.phrase_flags:
        found = [f"{flag.name}: {flag.reason}".strip(": ") for flag in review.flags]
        raise PlanFlagged(
            "the rights check stopped this change. " + " ".join([*review.phrase_flags, *found])
        )
    return review


async def _locked(settings: Any, production_id: str) -> dict[str, Any]:
    production = await asyncio.to_thread(sp.get_production, settings, production_id)
    if production is None:
        raise LookupError("production not found")
    if production["status"] != "brief_locked":
        raise pr.ProductionError(
            "shots are edited between the script and the filming; once a film is cut, "
            "send it back with notes"
        )
    return production


@activity.step("LINE_PRODUCER", doing="checking and pricing your change")
async def edit_shot(
    settings: Any, production_id: str, shot_id: str, fields: Mapping[str, Any]
) -> dict[str, Any]:
    """Change one planned shot. Call it inside ``with_vault``.

    Legal reads the new words first. Nothing is stored when it flags them.
    """
    production = await _locked(settings, production_id)
    plan = await asyncio.to_thread(storage_shots.get_shot_plan, settings, production_id)
    shot = next((s for scene in plan for s in scene["shots"] if s["id"] == shot_id), None)
    if shot is None:
        raise LookupError("shot not found in this production")
    changed = board.checked_edit(shot, fields)
    if changed:
        if words := board.new_words(changed):
            await _legal(words, directed_brief(production).content_type)
        shot.update(changed)
    scenes = pr.parse_shot_plan(plan)
    # The price and its stop come first: a changed shot is never filmed at the old price.
    record = {**_script_of(production), "status": "ready"}
    settled = await asyncio.to_thread(settle, settings, production, scenes, record)
    if changed:
        at = datetime.now(UTC).isoformat()
        await asyncio.to_thread(
            storage_shots.edit_planned_shot, settings, production_id, shot_id, changed, at
        )
    return settled


@activity.step("LINE_PRODUCER", doing="checking and pricing your shot plan")
async def replace_plan(
    settings: Any, production_id: str, raw_scenes: list[dict[str, Any]]
) -> dict[str, Any]:
    """Take a whole plan that was written outside the studio. Call it inside ``with_vault``."""
    production = await _locked(settings, production_id)
    scenes = pr.parse_shot_plan(raw_scenes)
    review = await _legal(sc.script_text(scenes), directed_brief(production).content_type)
    stored = await asyncio.to_thread(
        functools.partial(storage_shots.replace_shot_plan, settings, production_id, raw_scenes)
    )
    record = {**_script_of(production), "source": "client", "rights_review": review.to_dict()}
    settled = await asyncio.to_thread(settle, settings, production, scenes, record)
    return {**stored, "cost_hold": settled["cost_hold"]}

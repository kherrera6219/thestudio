"""The script, the creative plan and the shot-list estimate."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ... import storage_assets, storage_shots, studio_direction, studio_intake, studio_writing
from ... import storage_productions as sp
from ...auth import AuthContext
from ...studio import activity, progress, rights
from ...studio import script as sc
from ...studio.direction import directed_brief
from .._deps import MUTATION_AUTH_DEP
from ._jobs import NO_WAIT_DEP, run_step
from ._shared import ONE_MODE_DEP, call, route_id, with_vault

router = APIRouter()


class ScriptRequest(BaseModel):
    # Provider keys for this call only; never stored.
    vault: dict[str, str] = Field(default_factory=dict)


class EstimateApproval(BaseModel):
    cost_cap_usd: float = Field(gt=0)
    # Accepted from older callers and not used: the key says who approved.
    approved_by: str = Field(default="", max_length=160)


@router.post("/internal/productions/{production_id}/script", dependencies=[ONE_MODE_DEP])
async def write_script(
    request: Request,
    production_id: str,
    payload: ScriptRequest,
    no_wait: bool = NO_WAIT_DEP,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> Any:
    """The Story department writes and reviews the script for a locked brief.

    The outcome is one of:

    - ``needs_revision``: the Script Editor did not approve; the plan is unchanged.
    - ``rights_blocked``: Legal flagged the script; the plan is unchanged.
    - ``needs_approval``: the shot plan is stored, but its estimate passes the cap
      and production stays stopped until ``approve-estimate``.
    - ``ready``: the shot plan is stored and within the cap.
    """
    pid = route_id(production_id, "production_id")
    current = await call(request, sp.get_production, pid)
    if current is None:
        raise HTTPException(status_code=404, detail="production not found")
    if current["status"] != "brief_locked":
        raise HTTPException(status_code=409, detail="the script is written after the brief locks")
    brief_dict = {"title": current["title"], **(current["brief"] or {})}

    # Held like a shoot: two writers would pay twice, and a shoot must not start on a
    # shot plan that is about to be replaced.
    async def write() -> dict[str, Any]:
        with activity.for_production(pid):
            return await _write_script(request, pid, payload, current, brief_dict)

    return await run_step(request, pid, "script", no_wait, write)


def _stored_plan(current: dict[str, Any], digest: str) -> dict[str, Any] | None:
    stored = (current.get("metadata") or {}).get("direction")
    if isinstance(stored, dict) and stored.get("plan") and stored.get("brief_digest") == digest:
        return stored
    return None


async def _creative_plan(
    request: Request,
    pid: str,
    payload: ScriptRequest,
    current: dict[str, Any],
    brief_dict: dict[str, Any],
) -> dict[str, Any]:
    """The production's creative plan: the stored one, or a new one for this brief."""
    digest = rights.text_digest(brief_dict)
    if stored := _stored_plan(current, digest):
        return stored
    series = str(brief_dict.get("series") or "")
    guide = await call(request, storage_assets.series_style_guide, series, pid) if series else None
    direction = await with_vault(
        payload.vault, lambda: studio_direction.prepare(brief_dict, series_guide=guide)
    )
    direction["brief_digest"] = digest
    await call(request, sp.update_production, pid, metadata={"direction": direction})
    return direction


async def _write_script(
    request: Request,
    pid: str,
    payload: ScriptRequest,
    current: dict[str, Any],
    brief_dict: dict[str, Any],
) -> dict[str, Any]:
    planned = _stored_plan(current, rights.text_digest(brief_dict)) is not None
    with progress.measured(*studio_writing.expected_calls(brief_dict, planned=planned)):
        return await _plan_and_write(request, pid, payload, current, brief_dict)


async def _plan_and_write(
    request: Request,
    pid: str,
    payload: ScriptRequest,
    current: dict[str, Any],
    brief_dict: dict[str, Any],
) -> dict[str, Any]:
    direction = await _creative_plan(request, pid, payload, current, brief_dict)
    with activity.saying("writing the script"):
        result = await with_vault(
            payload.vault, lambda: studio_writing.write_script(brief_dict, direction)
        )
    record: dict[str, Any] = {
        "brief_digest": direction["brief_digest"],
        "drafts": result.drafts,
        "source": result.source,
        "writer_model": result.writer_model,
        "review": result.review.to_dict(),
        "history": result.history,
    }
    if result.outline:
        record["outline"] = result.outline
        record["outline_source"] = result.outline_source
    if result.acts:
        record["acts"] = result.acts
    if result.fact_check is not None:
        record["fact_check"] = result.fact_check
    if not result.review.approved:
        record["status"] = "needs_revision"
        record["draft"] = result.raw_scenes
        await call(request, sp.update_production, pid, metadata={"script": record})
        return {"production_id": pid, **record}

    review = await with_vault(
        payload.vault,
        lambda: studio_writing.review_script_rights(
            result.scenes, content_type=str((current.get("brief") or {}).get("content_type") or "")
        ),
    )
    record["rights_review"] = review.to_dict()
    if review.flags or review.phrase_flags:
        record["status"] = "rights_blocked"
        record["draft"] = result.raw_scenes
        await call(request, sp.update_production, pid, metadata={"script": record})
        return {"production_id": pid, **record}

    plan = await call(request, storage_shots.replace_shot_plan, pid, result.raw_scenes)
    brief = directed_brief({**current, "metadata": {"direction": direction}})
    estimate = sc.reestimate(result.scenes, brief, studio_intake.studio_rates())
    cap = current.get("cost_cap_usd")
    hold = None
    if sc.over_cap(estimate.total_usd, cap):
        hold = {"estimate_usd": estimate.total_usd, "cost_cap_usd": cap}
    record["status"] = "needs_approval" if hold else "ready"
    record["storyboard"] = sc.storyboard_frames(result.scenes, brief)
    record["estimate"] = {
        "basis": "shot_list",
        "total_usd": estimate.total_usd,
        "lines": estimate.lines,
        "shots": estimate.shots,
        "runtime_s": estimate.runtime_s,
    }
    await call(
        request,
        sp.record_script_outcome,
        pid,
        estimate_usd=estimate.total_usd,
        metadata={"script": record},
        hold=hold,
    )
    return {"production_id": pid, **record, "plan": plan, "cost_hold": hold}


@router.post("/internal/productions/{production_id}/approve-estimate")
async def approve_estimate(
    request: Request,
    production_id: str,
    payload: EstimateApproval,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Approve a higher cap after the shot-list estimate, or a shoot in progress, hit it."""
    pid = route_id(production_id, "production_id")
    return await call(
        request,
        sp.approve_estimate,
        pid,
        cost_cap_usd=payload.cost_cap_usd,
    )

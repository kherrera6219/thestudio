"""Production API: theStudio productions, shot plans, assets and takes.

Internal routes (orchestrator-to-console, like the project decision routes).
Reads need ``INTERNAL_AUTH``; writes need ``MUTATION_AUTH``. Rule violations
answer 400 or 409, missing records 404.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, cast

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import (
    object_store,
    storage_benchmark,
    storage_spend,
    studio_benchmark,
    studio_changes,
    studio_direction,
    studio_generation,
    studio_intake,
    studio_qc,
    studio_render,
    studio_shoot,
    studio_storage,
    studio_writing,
)
from .. import storage_productions as sp
from ..auth import AuthContext
from ..studio import activity, art, changes, creative_record, producer, rights, status_sheet
from ..studio import bible as story_bible
from ..studio import production_records as pr
from ..studio import script as sc
from ..studio.brief import normalize_brief
from ..studio.cost import estimate_from_runtime
from ..studio.direction import directed_brief
from ..studio.media_providers import MediaKind, MediaRequest, ProviderError
from ._deps import INTERNAL_AUTH_DEP, MUTATION_AUTH_DEP

LOGGER = logging.getLogger(__name__)

router = APIRouter()


class ProductionCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    tier: str = Field(default="short", max_length=40)
    brief: dict[str, Any] = Field(default_factory=dict)
    project_id: str | None = Field(default=None, max_length=128)
    mission_id: str | None = Field(default=None, max_length=128)
    target_runtime_s: float | None = Field(default=None, gt=0, le=36000)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProductionPatch(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    status: str | None = Field(default=None, max_length=40)
    mission_id: str | None = Field(default=None, max_length=128)
    brief: dict[str, Any] | None = None
    target_runtime_s: float | None = Field(default=None, gt=0, le=36000)
    metadata: dict[str, Any] | None = None


class BriefLockRequest(BaseModel):
    cost_cap_usd: float = Field(ge=0)
    # Optional: the server prices the brief itself and keeps the higher figure.
    cost_estimate_usd: float | None = Field(default=None, ge=0)
    locked_by: str = Field(default="operator", max_length=160)
    # A written sign-off that lets a brief lock without a clear model rights review.
    rights_override_note: str | None = Field(default=None, max_length=2000)


class ProducerMessage(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    # Used only until the production has a saved conversation of its own.
    history: list[dict[str, Any]] = Field(default_factory=list, max_length=40)
    # Picks from the question cards, keyed by question id.
    answers: dict[str, str] = Field(default_factory=dict, max_length=20)
    # Provider keys for this call only; never stored.
    vault: dict[str, str] = Field(default_factory=dict)


class RightsReviewRequest(BaseModel):
    vault: dict[str, str] = Field(default_factory=dict)


class ScriptRequest(BaseModel):
    # Provider keys for this call only; never stored.
    vault: dict[str, str] = Field(default_factory=dict)


class GenerateRequest(BaseModel):
    kind: str = Field(pattern="^(image|video|voice|music)$")
    prompt: str = Field(min_length=1, max_length=4000)
    duration_s: float | None = Field(default=None, gt=0, le=600)
    aspect_ratio: str | None = Field(default=None, max_length=8)
    shot_id: str | None = Field(default=None, max_length=128)
    role: str = Field(default="clip", max_length=40)
    voice: str | None = Field(default=None, max_length=40)
    resolution: str | None = Field(default=None, pattern="^(720p|1080p|4k)$")
    # Provider keys for this call only; never stored.
    vault: dict[str, str] = Field(default_factory=dict)


class StoryboardRequest(BaseModel):
    limit: int = Field(default=50, ge=1, le=500)
    vault: dict[str, str] = Field(default_factory=dict)


class RenderRequest(BaseModel):
    # Render shots that lost their footage as gaps instead of refusing.
    allow_gaps: bool = False
    wait: bool = False


class ActReviewRequest(BaseModel):
    decision: str = Field(pattern="^(approve|changes)$")
    notes: str = Field(default="", max_length=4000)
    reviewer: str = Field(default="operator", max_length=120)


class CleanupRequest(BaseModel):
    # Preview by default: deleting media cannot be undone.
    dry_run: bool = True


class ReviewRequest(BaseModel):
    decision: str = Field(pattern="^(approve|changes)$")
    notes: str = Field(default="", max_length=4000)
    reviewer: str = Field(default="operator", max_length=120)
    master_asset_id: str | None = None


class ChangePlanRequest(BaseModel):
    # One more note, for a cut that is already back in production.
    notes: str = Field(default="", max_length=4000)
    vault: dict[str, str] = Field(
        default_factory=dict, description="per-request provider keys; never stored"
    )


class ApplyChangesRequest(BaseModel):
    plan_id: str = Field(min_length=1, max_length=128)
    # The changes to make; leave it out for all of them, or send none to keep the cut as it is.
    items: list[str] | None = Field(default=None, max_length=100)
    wait: bool = False
    vault: dict[str, str] = Field(
        default_factory=dict, description="per-request provider keys; never stored"
    )


class ProduceRequest(BaseModel):
    wait: bool = False
    # References to make again before the shoot, such as "character:pip".
    redo_references: list[str] = Field(default_factory=list, max_length=50)
    # References to film without, after they could not be made.
    film_without: list[str] = Field(default_factory=list, max_length=50)
    vault: dict[str, str] = Field(
        default_factory=dict, description="per-request provider keys; never stored"
    )


class BenchmarkRequest(BaseModel):
    label: str = Field(default="", max_length=120)
    keys: list[str] = Field(default_factory=list, max_length=20)
    vault: dict[str, str] = Field(
        default_factory=dict, description="per-request provider keys; never stored"
    )


class ShootRequest(BaseModel):
    max_parallel: int = Field(default=3, ge=1, le=8)
    # Run to the end before answering (tools and tests); otherwise run in the background.
    wait: bool = False
    # References to make again before the shoot, such as "character:pip".
    redo_references: list[str] = Field(default_factory=list, max_length=50)
    # References to film without, after they could not be made.
    film_without: list[str] = Field(default_factory=list, max_length=50)
    vault: dict[str, str] = Field(default_factory=dict)


class EstimateApproval(BaseModel):
    cost_cap_usd: float = Field(gt=0)
    approved_by: str = Field(default="operator", max_length=160)


class ShotPlanRequest(BaseModel):
    scenes: list[dict[str, Any]] = Field(min_length=1)


class AssetCreate(BaseModel):
    kind: str = Field(max_length=20)
    uri: str = Field(min_length=1, max_length=1024)
    role: str = Field(default="clip", max_length=60)
    shot_id: str | None = Field(default=None, max_length=128)
    content_digest: str | None = Field(default=None, max_length=200)
    mime_type: str | None = Field(default=None, max_length=120)
    duration_s: float | None = Field(default=None, ge=0)
    width: int | None = Field(default=None, ge=1, le=16384)
    height: int | None = Field(default=None, ge=1, le=16384)
    provider: str | None = Field(default=None, max_length=120)
    model: str | None = Field(default=None, max_length=160)
    cost_usd: float | None = Field(default=None, ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class TakeCreate(BaseModel):
    provider: str | None = Field(default=None, max_length=120)
    model: str | None = Field(default=None, max_length=160)
    prompt: str | None = Field(default=None, max_length=8000)
    status: str = Field(default="queued", max_length=20)
    asset_id: str | None = Field(default=None, max_length=128)
    cost_usd: float | None = Field(default=None, ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class TakePatch(BaseModel):
    status: str | None = Field(default=None, max_length=20)
    score: float | None = Field(default=None, ge=0, le=1)
    review_notes: str | None = Field(default=None, max_length=4000)
    asset_id: str | None = Field(default=None, max_length=128)


def _route_id(raw: str, label: str) -> str:
    try:
        return pr.clean_id(raw, label)
    except pr.ProductionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


async def _call[T](request: Request, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run a storage call off the event loop and map rule errors to HTTP answers."""
    import orchestrator.main as _main

    app = request.app
    await _main._ensure_db_ready(app)
    try:
        return await asyncio.to_thread(fn, app.state.settings, *args, **kwargs)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
    except pr.ProductionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _brief_review(
    raw_brief: dict[str, Any], title: str, tier: str
) -> tuple[dict[str, Any], list[str]]:
    """Normalize a submitted brief and collect what the Producer still has to resolve."""
    if not raw_brief:
        return {}, ["no brief yet"]
    brief, issues = normalize_brief({"title": title, **_with_tier(raw_brief, tier)})
    return brief.to_dict(), list(dict.fromkeys(issues))


def _with_tier(raw_brief: dict[str, Any], tier: str) -> dict[str, Any]:
    """The brief with its tier: its own, else what its runtime means, else ``tier``.

    A production starts as a Short before anyone has said how long it is, so its stored
    tier must not overrule a length the brief names.
    """
    if raw_brief.get("tier") or raw_brief.get("target_runtime_s"):
        return raw_brief
    return {**raw_brief, "tier": tier}


def _runtime_estimate(production: dict[str, Any]) -> dict[str, Any]:
    """The Line Producer's estimate before a shot list exists."""
    brief = production.get("brief") or {}
    runtime = production.get("target_runtime_s") or brief.get("target_runtime_s") or 0
    estimate = estimate_from_runtime(
        float(runtime or 0),
        studio_intake.studio_rates(),
        characters=len(brief.get("characters") or []) or 1,
        locations=len(brief.get("locations") or []) or 1,
    )
    return {
        "basis": "runtime",
        "total_usd": estimate.total_usd,
        "lines": estimate.lines,
        "planned_shots": estimate.shots,
        "runtime_s": estimate.runtime_s,
    }


async def _with_vault[T](vault: dict[str, str], coro_fn: Callable[[], Awaitable[T]]) -> T:
    """Make the caller's provider keys visible to this request's model calls only."""
    return await studio_generation.with_vault(vault, coro_fn)


@router.get("/internal/productions")
async def list_productions(
    request: Request,
    status: str | None = Query(default=None, max_length=40),
    project_id: str | None = Query(default=None, max_length=128),
    limit: int = Query(default=50, ge=1, le=200),
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    if status is not None and status not in pr.PRODUCTION_STATUSES:
        raise HTTPException(status_code=400, detail=f"unknown production status: {status}")
    productions = await _call(
        request, sp.list_productions, status=status, project_id=project_id, limit=limit
    )
    return {"productions": productions, "count": len(productions)}


@router.post("/internal/productions", status_code=201)
async def create_production(
    request: Request,
    payload: ProductionCreate,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    try:
        tier = pr.clean_tier(payload.tier)
    except pr.ProductionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    brief, issues = _brief_review(payload.brief, payload.title, tier)
    if brief:
        tier = brief["tier"]
    target = payload.target_runtime_s or (brief.get("target_runtime_s") if brief else None)
    production = await _call(
        request,
        sp.create_production,
        title=payload.title,
        tier=tier,
        brief=brief,
        project_id=_route_id(payload.project_id, "project_id") if payload.project_id else None,
        mission_id=_route_id(payload.mission_id, "mission_id") if payload.mission_id else None,
        target_runtime_s=target,
        metadata=payload.metadata,
    )
    return {**production, "brief_issues": issues}


@router.get("/internal/productions/{production_id}")
async def get_production(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    pid = _route_id(production_id, "production_id")
    production = await _call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    scenes = await _call(request, sp.get_shot_plan, pid)
    return {**production, "scenes": scenes}


@router.patch("/internal/productions/{production_id}")
async def patch_production(
    request: Request,
    production_id: str,
    payload: ProductionPatch,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    pid = _route_id(production_id, "production_id")
    brief = None
    issues: list[str] | None = None
    if payload.brief is not None:
        current = await _call(request, sp.get_production, pid)
        if current is None:
            raise HTTPException(status_code=404, detail="production not found")
        brief, issues = _brief_review(
            payload.brief, payload.title or current["title"], current["tier"]
        )
    updated = await _call(
        request,
        sp.update_production,
        pid,
        title=payload.title,
        status=payload.status,
        mission_id=_route_id(payload.mission_id, "mission_id") if payload.mission_id else None,
        brief=brief,
        tier=brief["tier"] if brief else None,
        target_runtime_s=payload.target_runtime_s,
        metadata=payload.metadata,
    )
    return updated if issues is None else {**updated, "brief_issues": issues}


@router.get("/internal/productions/{production_id}/estimate")
async def get_estimate(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    pid = _route_id(production_id, "production_id")
    production = await _call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    return {"production_id": pid, **_runtime_estimate(production)}


@router.post("/internal/productions/{production_id}/producer")
async def producer_message(
    request: Request,
    production_id: str,
    payload: ProducerMessage,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """One turn of the Producer chat. Updates the draft brief and returns what is open."""
    pid = _route_id(production_id, "production_id")
    current = await _call(request, sp.get_production, pid)
    if current is None:
        raise HTTPException(status_code=404, detail="production not found")
    if current["status"] != "draft":
        raise HTTPException(status_code=409, detail="the brief is locked; re-open it to change it")
    saved = producer.stored_conversation(current.get("metadata"))
    with activity.for_production(pid):
        turn = await _with_vault(
            payload.vault,
            lambda: studio_intake.producer_turn(
                brief={"title": current["title"], **(current["brief"] or {})},
                message=payload.message,
                history=saved.get("chat") or payload.history,
                answers=payload.answers,
            ),
        )
    runtime = turn.brief.get("target_runtime_s")
    try:
        runtime_value = float(runtime) if runtime not in (None, "") else None
    except TypeError, ValueError:
        runtime_value = None
    new_runtime = runtime_value if runtime_value and runtime_value > 0 else None
    estimate = _runtime_estimate(
        {
            "brief": turn.brief,
            "target_runtime_s": new_runtime or current.get("target_runtime_s"),
        }
    )
    await _call(
        request,
        sp.update_production,
        pid,
        brief=turn.brief,
        tier=normalize_brief(_with_tier(turn.brief, current["tier"]))[0].tier,
        title=str(turn.brief.get("title") or "").strip() or None,
        target_runtime_s=new_runtime,
        metadata={
            "producer": {
                **producer.conversation_after(
                    current.get("metadata"),
                    payload.message,
                    turn,
                    datetime.now(UTC).isoformat(),
                ),
                "estimate": estimate,
            }
        },
    )
    return {
        "production_id": pid,
        **turn.to_dict(),
        "estimate": estimate,
    }


@router.post("/internal/productions/{production_id}/rights-review")
async def rights_review(
    request: Request,
    production_id: str,
    payload: RightsReviewRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Legal and Clearances reviews the current brief; the verdict binds to its digest."""
    pid = _route_id(production_id, "production_id")
    current = await _call(request, sp.get_production, pid)
    if current is None:
        raise HTTPException(status_code=404, detail="production not found")
    with activity.for_production(pid):
        review = await _with_vault(
            payload.vault, lambda: studio_intake.review_rights(current["brief"])
        )
    await _call(request, sp.update_production, pid, metadata={"rights_review": review.to_dict()})
    return {"production_id": pid, **review.to_dict()}


@router.post("/internal/productions/{production_id}/lock-brief")
async def lock_brief(
    request: Request,
    production_id: str,
    payload: BriefLockRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    pid = _route_id(production_id, "production_id")
    current = await _call(request, sp.get_production, pid)
    if current is None:
        raise HTTPException(status_code=404, detail="production not found")
    normalized, issues = _brief_review(current["brief"], current["title"], current["tier"])
    issues = [issue for issue in issues if not producer.is_rights_issue(issue)]
    review = rights.review_from_dict(current["metadata"].get("rights_review"))
    rights_problems = rights.lock_blockers(
        review,
        rights.text_digest(current["brief"]),
        override_note=payload.rights_override_note,
    )
    if issues or rights_problems:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "the brief can't lock yet",
                "brief_issues": issues,
                "rights_issues": rights_problems,
            },
        )
    if normalized["tier"] != current["tier"]:
        await _call(request, sp.update_production, pid, tier=normalized["tier"])
    estimate = _runtime_estimate(current)
    total = max(estimate["total_usd"], payload.cost_estimate_usd or 0.0)
    extra: dict[str, Any] = {"estimate_at_lock": estimate}
    if payload.rights_override_note:
        extra["rights_override"] = {
            "note": payload.rights_override_note.strip(),
            "by": payload.locked_by,
        }
    return await _call(
        request,
        sp.lock_production_brief,
        pid,
        cost_estimate_usd=total,
        cost_cap_usd=payload.cost_cap_usd,
        locked_by=payload.locked_by,
        metadata=extra,
    )


@router.put("/internal/productions/{production_id}/shot-plan")
async def put_shot_plan(
    request: Request,
    production_id: str,
    payload: ShotPlanRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    pid = _route_id(production_id, "production_id")
    try:
        pr.parse_shot_plan(payload.scenes)
    except pr.ProductionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await _call(request, sp.replace_shot_plan, pid, payload.scenes)


@router.get("/internal/productions/{production_id}/assets")
async def get_assets(
    request: Request,
    production_id: str,
    kind: str | None = Query(default=None, max_length=20),
    limit: int = Query(default=200, ge=1, le=1000),
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    pid = _route_id(production_id, "production_id")
    assets = await _call(request, sp.list_assets, pid, kind=kind, limit=limit)
    return {"production_id": pid, "assets": assets}


@router.post("/internal/productions/{production_id}/assets", status_code=201)
async def post_asset(
    request: Request,
    production_id: str,
    payload: AssetCreate,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    pid = _route_id(production_id, "production_id")
    try:
        pr.check_asset_kind(payload.kind)
        pr.check_asset_uri(payload.uri)
    except pr.ProductionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await _call(
        request,
        sp.record_asset,
        pid,
        kind=payload.kind,
        uri=payload.uri,
        role=payload.role,
        shot_plan_id=_route_id(payload.shot_id, "shot_id") if payload.shot_id else None,
        content_digest=payload.content_digest,
        mime_type=payload.mime_type,
        duration_s=payload.duration_s,
        width=payload.width,
        height=payload.height,
        provider=payload.provider,
        model=payload.model,
        cost_usd=payload.cost_usd,
        metadata=payload.metadata,
    )


@router.get("/internal/productions/{production_id}/shots/{shot_id}/takes")
async def get_takes(
    request: Request,
    production_id: str,
    shot_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    pid = _route_id(production_id, "production_id")
    sid = _route_id(shot_id, "shot_id")
    takes = await _call(request, sp.list_takes, pid, sid)
    return {"production_id": pid, "shot_id": sid, "takes": takes}


@router.post("/internal/productions/{production_id}/shots/{shot_id}/takes", status_code=201)
async def post_take(
    request: Request,
    production_id: str,
    shot_id: str,
    payload: TakeCreate,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    pid = _route_id(production_id, "production_id")
    sid = _route_id(shot_id, "shot_id")
    return await _call(
        request,
        sp.record_take,
        pid,
        sid,
        provider=payload.provider,
        model=payload.model,
        prompt=payload.prompt,
        status=payload.status,
        asset_id=_route_id(payload.asset_id, "asset_id") if payload.asset_id else None,
        cost_usd=payload.cost_usd,
        metadata=payload.metadata,
    )


@router.patch("/internal/productions/{production_id}/takes/{take_id}")
async def patch_take(
    request: Request,
    production_id: str,
    take_id: str,
    payload: TakePatch,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    pid = _route_id(production_id, "production_id")
    tid = _route_id(take_id, "take_id")
    return await _call(
        request,
        sp.update_take,
        pid,
        tid,
        status=payload.status,
        score=payload.score,
        review_notes=payload.review_notes,
        asset_id=_route_id(payload.asset_id, "asset_id") if payload.asset_id else None,
    )


@router.post("/internal/productions/{production_id}/script")
async def write_script(
    request: Request,
    production_id: str,
    payload: ScriptRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """The Story department writes and reviews the script for a locked brief.

    The outcome is one of:

    - ``needs_revision``: the Script Editor did not approve; the plan is unchanged.
    - ``rights_blocked``: Legal flagged the script; the plan is unchanged.
    - ``needs_approval``: the shot plan is stored, but its estimate passes the cap
      and production stays stopped until ``approve-estimate``.
    - ``ready``: the shot plan is stored and within the cap.
    """
    pid = _route_id(production_id, "production_id")
    current = await _call(request, sp.get_production, pid)
    if current is None:
        raise HTTPException(status_code=404, detail="production not found")
    if current["status"] != "brief_locked":
        raise HTTPException(status_code=409, detail="the script is written after the brief locks")
    brief_dict = {"title": current["title"], **(current["brief"] or {})}
    # Held like a shoot: two writers would pay twice, and a shoot must not start on a
    # shot plan that is about to be replaced.
    _claim(request.app, pid, "script")
    try:
        with activity.for_production(pid):
            return await _write_script(request, pid, payload, current, brief_dict)
    finally:
        _release_claim(request.app, pid, "script")


async def _creative_plan(
    request: Request,
    pid: str,
    payload: ScriptRequest,
    current: dict[str, Any],
    brief_dict: dict[str, Any],
) -> dict[str, Any]:
    """The production's creative plan: the stored one, or a new one for this brief."""
    digest = rights.text_digest(brief_dict)
    stored = (current.get("metadata") or {}).get("direction")
    if isinstance(stored, dict) and stored.get("plan") and stored.get("brief_digest") == digest:
        return stored
    series = str(brief_dict.get("series") or "")
    guide = await _call(request, sp.series_style_guide, series, pid) if series else None
    direction = await _with_vault(
        payload.vault, lambda: studio_direction.prepare(brief_dict, series_guide=guide)
    )
    direction["brief_digest"] = digest
    await _call(request, sp.update_production, pid, metadata={"direction": direction})
    return direction


async def _write_script(
    request: Request,
    pid: str,
    payload: ScriptRequest,
    current: dict[str, Any],
    brief_dict: dict[str, Any],
) -> dict[str, Any]:
    direction = await _creative_plan(request, pid, payload, current, brief_dict)
    result = await _with_vault(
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
        await _call(request, sp.update_production, pid, metadata={"script": record})
        return {"production_id": pid, **record}

    review = await _with_vault(
        payload.vault,
        lambda: studio_writing.review_script_rights(
            result.scenes, content_type=str((current.get("brief") or {}).get("content_type") or "")
        ),
    )
    record["rights_review"] = review.to_dict()
    if review.flags or review.phrase_flags:
        record["status"] = "rights_blocked"
        record["draft"] = result.raw_scenes
        await _call(request, sp.update_production, pid, metadata={"script": record})
        return {"production_id": pid, **record}

    plan = await _call(request, sp.replace_shot_plan, pid, result.raw_scenes)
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
    await _call(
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
    pid = _route_id(production_id, "production_id")
    return await _call(
        request,
        sp.approve_estimate,
        pid,
        cost_cap_usd=payload.cost_cap_usd,
        approved_by=payload.approved_by,
    )


GENERATING_STATUSES = frozenset({"brief_locked", "in_production", "in_review"})


def _generation_guard(production: dict[str, Any] | None) -> dict[str, Any]:
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    if production["status"] not in GENERATING_STATUSES:
        raise HTTPException(status_code=409, detail="nothing is generated before the brief locks")
    if (production.get("metadata") or {}).get("cost_hold"):
        raise HTTPException(
            status_code=409, detail="the shot-list estimate passes the cap; approve it first"
        )
    return production


async def _generate_and_record(
    request: Request,
    production: dict[str, Any],
    media: MediaRequest,
    vault: dict[str, str],
    *,
    role: str,
    shot_id: str | None,
) -> dict[str, Any]:
    """Review, generate, store and record one asset; map failures to HTTP answers."""
    pid = production["production_id"]
    try:
        registry = studio_generation.registry_for(vault)
    except LookupError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    try:
        return await studio_shoot.run_job(
            request.app.state.settings, registry, pid, media, vault, role=role, shot_id=shot_id
        )
    except storage_spend.SpendRefused as exc:
        raise HTTPException(
            status_code=409, detail={"status": "over_cap", "scope": exc.scope, "message": str(exc)}
        ) from exc
    except studio_generation.GenerationBlocked as exc:
        raise HTTPException(
            status_code=409,
            detail={"status": "rights_blocked", "rights_review": exc.review.to_dict()},
        ) from exc
    except studio_generation.GenerationEscalated as exc:
        raise HTTPException(
            status_code=422,
            detail={"status": "escalated", "refusals": exc.reasons, "prompts": exc.prompts},
        ) from exc
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except studio_shoot.StorageUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"object storage: {exc}") from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
    except pr.ProductionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/internal/studio/providers")
async def get_media_providers(_: AuthContext = INTERNAL_AUTH_DEP) -> dict[str, Any]:
    """The configured media provider, its models, prices and commercial-use terms."""
    return studio_generation.providers_snapshot()


@router.post("/internal/productions/{production_id}/generate", status_code=201)
async def generate_asset(
    request: Request,
    production_id: str,
    payload: GenerateRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Generate one image, clip, voice line or music cue and record it as an asset."""
    pid = _route_id(production_id, "production_id")
    shot_id = _route_id(payload.shot_id, "shot_id") if payload.shot_id else None
    production = _generation_guard(await _call(request, sp.get_production, pid))
    options: dict[str, Any] = {}
    if payload.voice:
        options["voice"] = payload.voice
    if payload.resolution:
        options["resolution"] = payload.resolution
    media = MediaRequest(
        kind=MediaKind(payload.kind),
        prompt=payload.prompt,
        duration_s=payload.duration_s,
        aspect_ratio=payload.aspect_ratio,
        options=options,
    )
    return await _generate_and_record(
        request, production, media, payload.vault, role=payload.role, shot_id=shot_id
    )


@router.post("/internal/productions/{production_id}/storyboard/generate")
async def generate_storyboard(
    request: Request,
    production_id: str,
    payload: StoryboardRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Generate the planned storyboard frames from the approved script, one image each."""
    pid = _route_id(production_id, "production_id")
    production = _generation_guard(await _call(request, sp.get_production, pid))
    script = dict((production.get("metadata") or {}).get("script") or {})
    frames = [dict(f) for f in script.get("storyboard") or [] if isinstance(f, dict)]
    if not frames:
        raise HTTPException(status_code=409, detail="write the script before the storyboard")
    aspect = studio_shoot._aspect(production)
    failures: list[dict[str, Any]] = []
    _claim(request.app, pid, "storyboard")
    try:
        await _make_storyboard_frames(request, production, payload, frames, aspect, failures)
    finally:
        _release_claim(request.app, pid, "storyboard")
    made = sum(1 for f in frames if f.pop("_made_now", False))
    script["storyboard"] = frames
    await _call(request, sp.update_production, pid, metadata={"script": script})
    return {
        "production_id": pid,
        "generated": made,
        "failed": failures,
        "remaining": sum(1 for f in frames if f.get("status") != "generated"),
        "storyboard": frames,
    }


async def _make_storyboard_frames(
    request: Request,
    production: dict[str, Any],
    payload: StoryboardRequest,
    frames: list[dict[str, Any]],
    aspect: str,
    failures: list[dict[str, Any]],
) -> None:
    """Generate up to ``payload.limit`` missing frames; marks each frame made now.

    Frames that failed in an earlier call are tried again.
    """
    made = 0
    for frame in frames:
        if frame.get("status") == "generated":
            continue
        if made >= payload.limit:
            break
        media = MediaRequest(kind=MediaKind.IMAGE, prompt=str(frame["prompt"]), aspect_ratio=aspect)
        try:
            asset = await _generate_and_record(
                request,
                production,
                media,
                payload.vault,
                role="storyboard",
                shot_id=str(frame["shot_id"]),
            )
        except HTTPException as exc:
            frame["status"] = "failed"
            frame["error"] = exc.detail
            failures.append({"shot_id": frame["shot_id"], "status": exc.status_code})
            blocked = isinstance(exc.detail, dict) and exc.detail.get("status") != "over_cap"
            if exc.status_code in {409, 502, 503} and not blocked:
                break  # budget, provider or storage trouble: stop the run
            continue
        frame.pop("error", None)
        frame["status"] = "generated"
        frame["asset_id"] = asset["asset_id"]
        frame["_made_now"] = True
        production["cost_actual_usd"] = (production.get("cost_actual_usd") or 0) + (
            asset.get("cost_usd") or 0
        )
        made += 1


def _busy(app: Any) -> dict[str, str]:
    """Which job holds each production right now (one at a time per production)."""
    busy = getattr(app.state, "studio_busy", None)
    if busy is None:
        busy = {}
        app.state.studio_busy = busy
    return busy


def _claim(app: Any, pid: str, job: str) -> None:
    """Hold the production for one job, or answer 409 if another job holds it.

    Shoots, QC, production runs, renders, storyboards and media cleanup all
    claim the same hold, so two of them can never generate (and pay for) the
    same shots at once.
    """
    maintenance = getattr(app.state, "maintenance_job", None)
    if maintenance and maintenance["kind"] == "restore" and maintenance["status"] == "running":
        raise HTTPException(status_code=409, detail="a backup is being restored; wait for it")
    busy = _busy(app)
    holder = busy.get(pid)
    if holder is not None:
        raise HTTPException(
            status_code=409,
            detail=f"the studio is already working on this production ({holder})",
        )
    busy[pid] = job


def _release_claim(app: Any, pid: str, job: str) -> None:
    busy = _busy(app)
    if busy.get(pid) == job:
        busy.pop(pid, None)


def _claim_task(app: Any, pid: str, job: str, task: asyncio.Task[Any]) -> None:
    """Keep the hold until a background job's task ends."""
    task.add_done_callback(lambda _done: _release_claim(app, pid, job))


def _failure_message(exc: Exception) -> str:
    """What the console says about a run that broke off.

    The studio's own errors are written for people. Any other error's text can be a bare
    key, or a connection string, so only its type is shown; the log has the rest.
    """
    ours = type(exc).__module__.startswith("orchestrator.")
    if (ours or type(exc) in {LookupError, RuntimeError, ValueError}) and str(exc).strip():
        return str(exc)[:500]
    return f"an unexpected error ended the run ({type(exc).__name__}); the service log has details"


def _in_background(
    app: Any, pid: str, name: str, run: Callable[[], Any]
) -> asyncio.Task[dict[str, Any]]:
    """Run a claimed job; a failure is logged and kept on the production as ``metadata[name]``."""

    async def _guarded() -> dict[str, Any]:
        try:
            return cast("dict[str, Any]", await run())
        except Exception as exc:
            LOGGER.exception("%s for %s failed", name, pid)
            failure = {"status": "failed", "error": _failure_message(exc)}
            await asyncio.to_thread(
                lambda: sp.update_production(app.state.settings, pid, metadata={name: failure})
            )
            return failure

    task = asyncio.create_task(_guarded(), name=f"studio-{name}-{pid}")
    _claim_task(app, pid, name, task)
    return task


def _settle_notes_first(production: dict[str, Any]) -> None:
    """Filming goes on once the user has agreed to what their notes change and cost."""
    if production["status"] == "in_production" and changes.open_notes(production["metadata"]):
        raise HTTPException(
            status_code=409,
            detail="your notes are waiting: agree to the changes in the screening room first",
        )


def _shoot_tasks(app: Any) -> dict[str, asyncio.Task[Any]]:
    tasks = getattr(app.state, "studio_shoots", None)
    if tasks is None:
        tasks = {}
        app.state.studio_shoots = tasks
    return tasks


@router.post("/internal/productions/{production_id}/shoot", status_code=202)
async def start_shoot(
    request: Request,
    production_id: str,
    payload: ShootRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Generate references, then a clip per shot. Runs in the background unless ``wait``."""
    pid = _route_id(production_id, "production_id")
    production = _generation_guard(await _call(request, sp.get_production, pid))
    if production["status"] == "in_review":
        raise HTTPException(status_code=409, detail="the production is in review")
    _settle_notes_first(production)
    tasks = _shoot_tasks(request.app)
    try:
        studio_generation.registry_for(payload.vault)
    except LookupError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    settings = request.app.state.settings
    _claim(request.app, pid, "shoot")

    async def _run() -> dict[str, Any]:
        return await studio_shoot.run_shoot(
            settings,
            pid,
            payload.vault,
            max_parallel=payload.max_parallel,
            redo_references=payload.redo_references,
            film_without=payload.film_without,
            retry_rejected=True,
        )

    if payload.wait:
        try:
            report = await _run()
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
        except pr.ProductionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        finally:
            _release_claim(request.app, pid, "shoot")
        return {"production_id": pid, "running": False, **report}

    tasks[pid] = _in_background(request.app, pid, "shoot", _run)
    return {"production_id": pid, "running": True, "status": "started"}


@router.get("/internal/productions/{production_id}/shoot")
async def get_shoot(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """The last shoot report and whether a shoot is running now."""
    pid = _route_id(production_id, "production_id")
    # Looked up before the report, so a shoot that ends meanwhile is never shown as
    # finished with the report it had before.
    task = _shoot_tasks(request.app).get(pid)
    running = bool(task is not None and not task.done())
    production = await _call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    report = (production.get("metadata") or {}).get("shoot") or {}
    return {
        "production_id": pid,
        "running": running,
        **report,
        "cost_actual_usd": production.get("cost_actual_usd"),
        "cost_cap_usd": production.get("cost_cap_usd"),
    }


@router.get("/internal/studio/spend")
async def get_studio_spend(
    request: Request,
    period: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """This month's settled and reserved generation spend against the monthly cap."""
    await _call(request, storage_spend.settle_interrupted)
    return await _call(request, storage_spend.spend_summary, period)


# ---------------------------------------------------------------------------
# Render, masters and screening (build-out PR 7)
# ---------------------------------------------------------------------------


def _render_tasks(app: Any) -> dict[str, asyncio.Task[Any]]:
    tasks = getattr(app.state, "studio_renders", None)
    if tasks is None:
        tasks = {}
        app.state.studio_renders = tasks
    return tasks


@router.post("/internal/productions/{production_id}/render", status_code=202)
async def start_render(
    request: Request,
    production_id: str,
    payload: RenderRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Cut the shots into one master per shape. Runs in the background unless ``wait``."""
    pid = _route_id(production_id, "production_id")
    production = await _call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    tasks = _render_tasks(request.app)
    try:
        client = studio_render.default_client()
    except studio_render.RenderUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    settings = request.app.state.settings

    async def _run() -> dict[str, Any]:
        return await studio_render.run_render(
            settings, pid, client=client, allow_gaps=payload.allow_gaps
        )

    if payload.wait:
        _claim(request.app, pid, "render")
        try:
            report = await _run()
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
        except pr.ProductionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except studio_render.RenderUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except studio_render.RenderFailed as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        finally:
            _release_claim(request.app, pid, "render")
        return {"production_id": pid, "running": False, **report}
    if production["status"] not in {"in_production", "in_review"}:
        raise HTTPException(
            status_code=409, detail=f"a {production['status']} production cannot be rendered"
        )

    _claim(request.app, pid, "render")
    tasks[pid] = _in_background(request.app, pid, "render", _run)
    return {"production_id": pid, "running": True, "status": "started"}


@router.get("/internal/productions/{production_id}/render")
async def get_render(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """The last render report and whether a render is running now."""
    pid = _route_id(production_id, "production_id")
    task = _render_tasks(request.app).get(pid)  # before the report, as in get_shoot
    running = bool(task is not None and not task.done())
    production = await _call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    report = (production.get("metadata") or {}).get("render") or {}
    return {"production_id": pid, "running": running, **report}


@router.get("/internal/productions/{production_id}/masters")
async def list_masters(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """Rendered masters, newest first, with their technical check and the review history."""
    pid = _route_id(production_id, "production_id")
    production = await _call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    masters = await _call(request, sp.list_assets, pid, kind="master", limit=None)
    masters.sort(key=lambda a: str(a.get("created_at") or ""), reverse=True)
    images = await _call(request, sp.list_assets, pid, kind="image", limit=None)
    thumbnails = sorted(
        (
            a
            for a in images
            if a.get("role") == "thumbnail" and not str(a.get("uri") or "").startswith("dryrun://")
        ),
        key=lambda a: str(a.get("created_at") or ""),
        reverse=True,
    )
    meta = production.get("metadata") or {}
    return {
        "production_id": pid,
        "status": production["status"],
        "masters": masters,
        "thumbnail": thumbnails[0] if thumbnails else None,
        "render": meta.get("render") or {},
        "reviews": meta.get("reviews") or [],
        "final_review": meta.get("final_review"),
    }


_PLAYABLE_KINDS = frozenset({"master", "video", "image", "voice", "music", "caption"})


@router.get("/internal/productions/{production_id}/assets/{asset_id}/content")
async def get_asset_content(
    request: Request,
    production_id: str,
    asset_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> Response:
    """The stored bytes of one asset, or the ``Range`` a player asks for, as a stream."""
    pid = _route_id(production_id, "production_id")
    aid = _route_id(asset_id, "asset_id")
    asset = await _call(request, sp.get_asset, pid, aid)
    if asset is None or asset.get("kind") not in _PLAYABLE_KINDS:
        raise HTTPException(status_code=404, detail="asset not found")
    headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "private, max-age=300",
        "X-Content-Type-Options": "nosniff",
    }
    try:
        media = await asyncio.to_thread(
            studio_render.open_media,
            request.app.state.settings,
            str(asset["uri"]),
            request.headers.get("range"),
        )
    except pr.ProductionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except object_store.RangeNotSatisfiable as exc:
        return Response(
            status_code=416, headers={**headers, "Content-Range": f"bytes */{exc.size}"}
        )
    except Exception as exc:
        LOGGER.warning("could not open asset %s of %s", aid, pid, exc_info=True)
        raise HTTPException(status_code=503, detail="object storage unavailable") from exc
    if media.length is not None:
        headers["Content-Length"] = str(media.length)
    if media.content_range:
        headers["Content-Range"] = media.content_range
    return StreamingResponse(
        media.chunks,
        status_code=206 if media.content_range else 200,
        media_type=str(asset.get("mime_type") or "application/octet-stream"),
        headers=headers,
    )


@router.get("/internal/productions/{production_id}/masters/{asset_id}/provenance")
async def get_master_provenance(
    request: Request,
    production_id: str,
    asset_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """A master's provenance manifest: ingredients, digests, AI label and disclosure step."""
    import json

    pid = _route_id(production_id, "production_id")
    aid = _route_id(asset_id, "asset_id")
    masters = await _call(request, sp.list_assets, pid, kind="master", limit=None)
    master = next((m for m in masters if m["asset_id"] == aid), None)
    record = ((master or {}).get("metadata") or {}).get("provenance") or {}
    if not record.get("manifest_uri"):
        raise HTTPException(status_code=404, detail="no provenance for this master")
    try:
        body = await asyncio.to_thread(
            studio_render.load_bytes, request.app.state.settings, str(record["manifest_uri"])
        )
    except pr.ProductionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail="object storage unavailable") from exc
    return {"manifest_sha256": record.get("manifest_sha256"), "manifest": json.loads(body)}


@router.post("/internal/productions/{production_id}/review")
async def review_production(
    request: Request,
    production_id: str,
    payload: ReviewRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Screening: approve the cut (delivered) or send it back with notes."""
    pid = _route_id(production_id, "production_id")
    return await _call(
        request,
        studio_render.record_review,
        pid,
        decision=payload.decision,
        notes=payload.notes,
        reviewer=payload.reviewer,
        master_asset_id=payload.master_asset_id,
    )


# ---------------------------------------------------------------------------
# Creative QC, the production run and the benchmark (build-out PR 8)
# ---------------------------------------------------------------------------


def _pipeline_tasks(app: Any) -> dict[str, asyncio.Task[Any]]:
    tasks = getattr(app.state, "studio_pipelines", None)
    if tasks is None:
        tasks = {}
        app.state.studio_pipelines = tasks
    return tasks


def _clients(vault: dict[str, str]) -> tuple[Any, Any]:
    try:
        registry = studio_generation.registry_for(vault)
        client = studio_render.default_client()
    except (LookupError, studio_render.RenderUnavailable) as exc:
        raise HTTPException(status_code=503, detail=str(exc).strip("'\"")) from exc
    return registry, client


async def _start(
    request: Request, pid: str, wait: bool, name: str, run: Callable[[], Any]
) -> dict[str, Any]:
    tasks = _pipeline_tasks(request.app)
    _claim(request.app, pid, name)
    if wait:
        try:
            report = await run()
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
        except pr.ProductionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except studio_render.RenderUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except studio_render.RenderFailed as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        finally:
            _release_claim(request.app, pid, name)
        return {"production_id": pid, "running": False, **report}
    tasks[pid] = _in_background(request.app, pid, name, run)
    return {"production_id": pid, "running": True, "status": "started"}


@router.post("/internal/productions/{production_id}/qc", status_code=202)
async def start_qc(
    request: Request,
    production_id: str,
    payload: ProduceRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Creative QC every shot and regenerate the failures."""
    pid = _route_id(production_id, "production_id")
    production = await _call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    if production["status"] != "in_production":
        raise HTTPException(status_code=409, detail="QC runs while the production is shooting")
    registry, client = _clients(payload.vault)
    settings = request.app.state.settings
    return await _start(
        request,
        pid,
        payload.wait,
        "qc",
        lambda: _with_vault(
            payload.vault,
            lambda: studio_qc.run_qc(
                settings, pid, payload.vault, client=client, registry=registry
            ),
        ),
    )


@router.post("/internal/productions/{production_id}/produce", status_code=202)
async def start_production_run(
    request: Request,
    production_id: str,
    payload: ProduceRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Run the studio on a locked brief: shoot, QC with redos, render. Stops for decisions."""
    pid = _route_id(production_id, "production_id")
    production = _generation_guard(await _call(request, sp.get_production, pid))
    if production["status"] == "in_review":
        raise HTTPException(status_code=409, detail="the production is in review")
    _settle_notes_first(production)
    registry, client = _clients(payload.vault)
    settings = request.app.state.settings
    return await _start(
        request,
        pid,
        payload.wait,
        "pipeline",
        lambda: _with_vault(
            payload.vault,
            lambda: studio_qc.run_production(
                settings,
                pid,
                payload.vault,
                registry=registry,
                client=client,
                redo_references=payload.redo_references,
                film_without=payload.film_without,
            ),
        ),
    )


# ---------------------------------------------------------------------------
# Changes from the screening notes
# ---------------------------------------------------------------------------


@router.get("/internal/productions/{production_id}/changes")
async def get_changes(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """The notes still open, the plan that waits for an answer and what is left to spend."""
    pid = _route_id(production_id, "production_id")
    busy = _busy(request.app).get(pid)  # before the report, as in get_shoot
    current = await _call(request, studio_changes.state, pid)
    return {**current, "busy": busy}


@router.post("/internal/productions/{production_id}/changes")
async def plan_changes(
    request: Request,
    production_id: str,
    payload: ChangePlanRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Turn the open screening notes into a priced plan. Nothing is changed or generated yet."""
    pid = _route_id(production_id, "production_id")
    try:
        registry = studio_generation.registry_for(payload.vault)
    except LookupError as exc:
        raise HTTPException(status_code=503, detail=str(exc).strip("'\"")) from exc
    _claim(request.app, pid, "notes")
    try:
        if payload.notes.strip():
            await _call(request, studio_changes.add_note, pid, payload.notes)
        await _with_vault(
            payload.vault,
            lambda: studio_changes.make_plan(request.app.state.settings, pid, registry),
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
    except pr.ProductionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    finally:
        _release_claim(request.app, pid, "notes")
    return {**await _call(request, studio_changes.state, pid), "busy": None}


@router.post("/internal/productions/{production_id}/apply-changes", status_code=202)
async def apply_changes(
    request: Request,
    production_id: str,
    payload: ApplyChangesRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Make the agreed changes, inside the approved cap, and run the studio to a new cut."""
    pid = _route_id(production_id, "production_id")
    registry, client = _clients(payload.vault)
    settings = request.app.state.settings
    _claim(request.app, pid, "notes")
    try:
        applied = await _call(request, studio_changes.agree, pid, payload.plan_id, payload.items)
    finally:
        _release_claim(request.app, pid, "notes")
    # Nothing awaits between the release and the run's own claim, so no other job gets in.
    run = await _start(
        request,
        pid,
        payload.wait,
        "pipeline",
        lambda: _with_vault(
            payload.vault,
            lambda: studio_qc.run_production(
                settings, pid, payload.vault, registry=registry, client=client
            ),
        ),
    )
    return {**run, "agreed_usd": applied["agreed_usd"], "skipped": applied["skipped"]}


@router.get("/internal/productions/{production_id}/produce")
async def get_production_run(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """Where the studio's run stands: the last pipeline, QC and render reports."""
    pid = _route_id(production_id, "production_id")
    task = _pipeline_tasks(request.app).get(pid)  # before the report, as in get_shoot
    running = bool(task is not None and not task.done())
    production = await _call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    meta = production.get("metadata") or {}
    return {
        "production_id": pid,
        "status": production["status"],
        "running": running,
        "notes_waiting": production["status"] == "in_production" and bool(changes.open_notes(meta)),
        "pipeline": meta.get("pipeline") or {},
        "qc": meta.get("qc") or {},
        "render": meta.get("render") or {},
    }


@router.post("/internal/studio/benchmark")
async def run_studio_benchmark(
    request: Request,
    payload: BenchmarkRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Write and score the fixed test briefs, store the run, compare with the last one."""
    import orchestrator.main as _main

    await _main._ensure_db_ready(request.app)
    try:
        return await _with_vault(
            payload.vault,
            lambda: studio_benchmark.run_benchmark(
                request.app.state.settings, label=payload.label, keys=payload.keys or None
            ),
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc


@router.get("/internal/studio/benchmark")
async def list_studio_benchmarks(
    request: Request,
    limit: int = Query(default=10, ge=1, le=100),
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """Recent benchmark runs, newest first."""
    runs = await _call(request, storage_benchmark.list_runs, limit=limit)
    return {"runs": runs}


# ---------------------------------------------------------------------------
# Media storage policy, story bible and reference search (build-out PR 12b)
# ---------------------------------------------------------------------------


@router.post("/internal/productions/{production_id}/cleanup")
async def cleanup_production_media(
    request: Request,
    production_id: str,
    payload: CleanupRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Preview, or with ``dry_run: false`` delete, media the production no longer uses.

    References, storyboards, the cut's takes and the newest master of each shape
    are always kept; other files wait out the retention window unless the
    production is delivered or cancelled.
    """
    import orchestrator.main as _main

    pid = _route_id(production_id, "production_id")
    await _main._ensure_db_ready(request.app)
    if not payload.dry_run:
        _claim(request.app, pid, "cleanup")
    try:
        return await studio_storage.run_cleanup(
            request.app.state.settings, pid, dry_run=payload.dry_run
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="production not found") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    finally:
        if not payload.dry_run:
            _release_claim(request.app, pid, "cleanup")


@router.get("/internal/productions/{production_id}/bible")
async def get_production_bible(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """The production's story and style bible, with each subject's reference images."""
    pid = _route_id(production_id, "production_id")
    production = await _call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    brief = directed_brief(production)
    images = await _call(request, sp.list_assets, pid, kind="image", limit=None)
    references = [
        a
        for a in images
        if a.get("role") in {"character_ref", "location_ref"} and not art.is_replaced(a)
    ]
    plan = await _call(request, sp.get_shot_plan, pid)
    return {
        "production_id": pid,
        **story_bible.build_bible(brief, references, plan=plan),
    }


@router.get("/internal/productions/{production_id}/status-sheet")
async def get_status_sheet(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """The status sheet the crew reads before each job: decided, done, open, next."""
    pid = _route_id(production_id, "production_id")
    production = await _call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    progress = await _call(request, sp.production_progress, pid)
    return {"production_id": pid, **status_sheet.build_sheet(production, progress)}


@router.get("/internal/productions/{production_id}/creative-record")
async def get_creative_record(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """What a person decided about this film, in order, with dates and their own words."""
    pid = _route_id(production_id, "production_id")
    production = await _call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    scenes = await _call(request, sp.get_shot_plan, pid)
    return {"production_id": pid, **creative_record.build_record(production, scenes)}


@router.get("/internal/studio/references")
async def search_studio_references(
    request: Request,
    q: str = Query(default="", max_length=300),
    series: str = Query(default="", max_length=120),
    kind: str = Query(default="", pattern="^(|character|location)$"),
    limit: int = Query(default=20, ge=1, le=story_bible.MAX_RESULTS),
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """Search earlier character and location references by name and description.

    A text search over what each reference was made from, not a visual search.
    With no query, the newest references (of the series, if given) come back.
    """
    candidates = await _call(request, sp.list_reference_assets, series=series.strip())
    if q.strip():
        results = story_bible.search_references(q, candidates, kind=kind, limit=limit)
    else:
        results = [
            {
                "asset_id": a.get("asset_id"),
                "production_id": a.get("production_id"),
                "production_title": a.get("production_title"),
                "series": a.get("series") or "",
                "subject": (a.get("metadata") or {}).get("subject"),
                "uri": a.get("uri"),
                "created_at": a.get("created_at"),
                "score": None,
            }
            for a in candidates
            if not kind
            or str((a.get("metadata") or {}).get("subject") or "").startswith(f"{kind}:")
        ][:limit]
    return {"query": q, "series": series.strip(), "results": results}


# ---------------------------------------------------------------------------
# Features: per-act screenings (build-out PR 13)
# ---------------------------------------------------------------------------


@router.get("/internal/productions/{production_id}/acts")
async def get_act_screenings(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """Each act's newest master, the decision on it, and the trailer."""
    pid = _route_id(production_id, "production_id")
    production = await _call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    acts = await _call(request, studio_render.act_screenings, production)
    render = (production.get("metadata") or {}).get("render") or {}
    return {
        "production_id": pid,
        "acts": acts,
        "waiting_on": [a["act"] for a in acts if a["decision"] != "approved"],
        "trailer": render.get("trailer"),
    }


@router.post("/internal/productions/{production_id}/acts/{act}/review")
async def review_act(
    request: Request,
    production_id: str,
    act: int,
    payload: ActReviewRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Screen one act: approve it, or send the film back with notes on that act."""
    pid = _route_id(production_id, "production_id")
    if act < 1 or act > 20:
        raise HTTPException(status_code=422, detail="act must be between 1 and 20")
    return await _call(
        request,
        studio_render.record_act_review,
        pid,
        act,
        decision=payload.decision,
        notes=payload.notes,
        reviewer=payload.reviewer,
    )

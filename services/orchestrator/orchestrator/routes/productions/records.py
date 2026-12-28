"""Production records: productions, shot plans, assets and takes."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any, Final

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ... import (
    sample_mode,
    storage_assets,
    storage_job_views,
    storage_jobs,
    storage_shots,
    storage_takes,
    studio_deletion,
    studio_plan,
)
from ... import storage_productions as sp
from ...auth import AuthContext
from ...studio import activity, progress
from ...studio import production_records as pr
from ...studio.roster import STUDIO_ROSTER
from .._deps import INTERNAL_AUTH_DEP, MUTATION_AUTH_DEP
from ._jobs import asked_of, run_step, step_problem
from ._shared import call, check_mode, route_id, with_vault
from .boards import answered
from .briefing import brief_review

router = APIRouter()

# How many pieces of the agents' work the page of a production lists.
CREW_SHOWN: Final[int] = 12
_ROLE_NAMES: Final[dict[str, str]] = {a.short_code: a.name for a in STUDIO_ROSTER}


def _refuse[**P](rule: Callable[P, None], *args: P.args, **kwargs: P.kwargs) -> None:
    """Answer 409 when a caller tries to write what only a studio step may."""
    try:
        rule(*args, **kwargs)
    except pr.ProductionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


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


class ShotPlanRequest(BaseModel):
    scenes: list[dict[str, Any]] = Field(min_length=1)
    # Provider keys for the rights check of a locked production; never stored.
    vault: dict[str, str] = Field(default_factory=dict)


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


@router.get("/internal/productions")
async def list_productions(
    request: Request,
    status: str | None = Query(default=None, max_length=100),
    project_id: str | None = Query(default=None, max_length=128),
    q: str = Query(default="", max_length=200),
    trash: bool = Query(default=False),
    summary: bool = Query(default=False),
    cursor: str | None = Query(default=None, max_length=400),
    limit: int = Query(default=50, ge=1, le=200),
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """Productions, newest activity first, a page at a time.

    ``next_cursor`` given back as ``cursor`` is the next page. ``status`` may name several,
    with commas. ``summary`` leaves out the brief
    and the reports. ``trash`` lists what is in the trash instead, with the days it has left.
    """
    unknown = set(status.split(",") if status is not None else ()) - set(pr.PRODUCTION_STATUSES)
    if unknown:
        raise HTTPException(
            status_code=400, detail=f"unknown production status: {', '.join(sorted(unknown))}"
        )
    wanted = sp.Wanted(status=status, project_id=project_id, query=q, trash=trash)
    page = await call(
        request,
        sp.page_productions,
        wanted,
        limit=limit,
        cursor=cursor,
        summary=summary or trash,
    )
    productions = page["productions"]
    if trash:
        productions = [{**p, **studio_deletion.kept_until(p["deleted_at"])} for p in productions]
        page = {**page, "productions": productions, "trash_days": studio_deletion.trash_days()}
    return {**page, "count": len(productions)}


@router.post("/internal/productions", status_code=201)
async def create_production(
    request: Request,
    payload: ProductionCreate,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    _refuse(pr.check_edit_metadata, payload.metadata)
    try:
        tier = pr.clean_tier(payload.tier)
    except pr.ProductionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    brief, issues = brief_review(payload.brief, payload.title, tier)
    if brief:
        tier = brief["tier"]
    target = payload.target_runtime_s or (brief.get("target_runtime_s") if brief else None)
    production = await call(
        request,
        sp.create_production,
        title=payload.title,
        tier=tier,
        brief=brief,
        project_id=route_id(payload.project_id, "project_id") if payload.project_id else None,
        mission_id=route_id(payload.mission_id, "mission_id") if payload.mission_id else None,
        target_runtime_s=target,
        metadata={**payload.metadata, **({"sample": True} if sample_mode.active() else {})},
        answer_extra={"brief_issues": issues},
    )
    return {**production, "brief_issues": issues}


@router.get("/internal/productions/{production_id}")
async def get_production(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    pid = route_id(production_id, "production_id")
    production = await call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    scenes = await call(request, storage_shots.get_shot_plan, pid)
    running, broken = await call(request, storage_job_views.production_jobs, pid)
    broken_step = None if running else await call(request, storage_job_views.broken_step, pid)
    return {
        **production,
        "scenes": scenes,
        "step_problem": step_problem(production["status"], broken_step),
        "running_job": running and await _running(request, running),
        "interrupted_run": None if running else _ended(production, broken, "interrupted"),
        "stopped_run": None if running else _ended(production, broken, "stopped"),
    }


def _crew(job: dict[str, Any]) -> list[dict[str, Any]]:
    """Which agents work on the job and what they did, as far as this process knows."""
    began = datetime.fromisoformat(job["started_at"])
    return [
        {
            "agents": [_ROLE_NAMES.get(code, code) for code in work.short_codes],
            "doing": work.doing,
            "started_at": work.started_at,
            "finished_at": work.finished_at,
            "usual_s": work.usual_s,
        }
        for work in activity.work_since(str(job["production_id"]), began, CREW_SHOWN)
    ]


async def _running(request: Request, job: dict[str, Any]) -> dict[str, Any]:
    """What is running, and how a stop that was asked for stands."""
    asked = job["stop_requested_at"]
    return {
        **{k: job[k] for k in ("kind", "step", "started_at", "stop_requested_at", "stop_now")},
        # What a step was asked: the words that the Producer is thinking about.
        "asked": asked_of(job),
        "progress": progress.of(str(job["production_id"])),
        "crew": _crew(job),
        "waiting_for": await call(request, storage_jobs.open_orders, job["job_id"]) if asked else 0,
    }


def _ended(
    production: dict[str, Any], job: dict[str, Any] | None, how: str
) -> dict[str, Any] | None:
    """The last run when it was interrupted or stopped, while a person can carry on with it."""
    if job is None or job["status"] != how:
        return None
    if production["status"] not in {"brief_locked", "in_production", "in_review"}:
        return None
    where = f" while {job['step']}" if job["step"] else ""
    ended = {"kind": job["kind"], "step": job["step"], "at": job["finished_at"]}
    if how == "interrupted":
        return {
            **ended,
            "request_id": job["request_id"] or "",
            "reason": job["error"],
            "message": f"The last run was interrupted{where}: {job['error']}.",
        }
    return {
        **ended,
        "by": job["stop_requested_by"],
        "requested_at": job["stop_requested_at"],
        "now": job["stop_now"],
        # Sent orders at that moment: kept, or lost and counted when it was stopped at once.
        "open_orders": job["stop_open_orders"] or 0,
        "message": f"The last run was stopped{where}. Carry on makes only what is missing.",
    }


# What the activity log calls a move that a person makes with a plain edit.
_MOVES = {"draft": "brief_reopened", "cancelled": "production_cancelled"}


@router.patch("/internal/productions/{production_id}")
async def patch_production(
    request: Request,
    production_id: str,
    payload: ProductionPatch,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Edit a production's own fields. Reviews, approvals, holds and delivery have their routes."""
    pid = route_id(production_id, "production_id")
    _refuse(pr.check_edit_status, payload.status)
    _refuse(pr.check_edit_metadata, payload.metadata)
    brief = None
    issues: list[str] | None = None
    decision = None
    current: dict[str, Any] | None = None
    if payload.brief is not None or payload.status is not None:
        current = await call(request, sp.get_production, pid)
        if current is None:
            raise HTTPException(status_code=404, detail="production not found")
        if payload.status not in {None, current["status"]}:
            action = _MOVES.get(str(payload.status), "production_moved")
            moved = {"from": current["status"], "to": payload.status}
            decision = sp.Decision(action, current["status"], moved)
    if payload.brief is not None and current is not None:
        brief, issues = brief_review(
            payload.brief, payload.title or current["title"], current["tier"]
        )
    updated = await call(
        request,
        sp.update_production,
        pid,
        title=payload.title,
        status=payload.status,
        mission_id=route_id(payload.mission_id, "mission_id") if payload.mission_id else None,
        brief=brief,
        tier=brief["tier"] if brief else None,
        target_runtime_s=payload.target_runtime_s,
        metadata=payload.metadata,
        decision=decision,
    )
    return updated if issues is None else {**updated, "brief_issues": issues}


@router.put("/internal/productions/{production_id}/shot-plan")
async def put_shot_plan(
    request: Request,
    production_id: str,
    payload: ShotPlanRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Replace the shots. Once the brief is locked they need a rights check and a new price."""
    pid = route_id(production_id, "production_id")
    try:
        pr.parse_shot_plan(payload.scenes)
    except pr.ProductionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    current = await call(request, sp.get_production, pid)
    if current is None or current["status"] != "brief_locked":
        return await call(request, storage_shots.replace_shot_plan, pid, payload.scenes)
    check_mode(current)
    settings = request.app.state.settings

    async def replace() -> dict[str, Any]:
        with activity.for_production(pid):
            return await with_vault(
                payload.vault, lambda: studio_plan.replace_plan(settings, pid, payload.scenes)
            )

    stored: dict[str, Any] = await answered(run_step(request, pid, "shot", False, replace))
    return stored


@router.get("/internal/productions/{production_id}/assets")
async def get_assets(
    request: Request,
    production_id: str,
    kind: str | None = Query(default=None, max_length=20),
    cursor: str | None = Query(default=None, max_length=400),
    limit: int = Query(default=200, ge=1, le=1000),
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """A production's files, newest first; ``next_cursor`` as ``cursor`` is the next page."""
    pid = route_id(production_id, "production_id")
    page = await call(
        request, storage_assets.page_assets, pid, kind=kind, limit=limit, cursor=cursor
    )
    return {"production_id": pid, **page}


@router.post("/internal/productions/{production_id}/assets", status_code=201)
async def post_asset(
    request: Request,
    production_id: str,
    payload: AssetCreate,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    pid = route_id(production_id, "production_id")
    try:
        kind = pr.check_asset_kind(payload.kind)
        pr.check_asset_uri(payload.uri)
    except pr.ProductionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _refuse(pr.check_added_asset, kind, payload.metadata)
    return await call(
        request,
        storage_assets.record_asset,
        pid,
        kind=payload.kind,
        uri=payload.uri,
        role=payload.role,
        shot_plan_id=route_id(payload.shot_id, "shot_id") if payload.shot_id else None,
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
    pid = route_id(production_id, "production_id")
    sid = route_id(shot_id, "shot_id")
    takes = await call(request, storage_takes.list_takes, pid, sid)
    return {"production_id": pid, "shot_id": sid, "takes": takes}


@router.post("/internal/productions/{production_id}/shots/{shot_id}/takes", status_code=201)
async def post_take(
    request: Request,
    production_id: str,
    shot_id: str,
    payload: TakeCreate,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    pid = route_id(production_id, "production_id")
    sid = route_id(shot_id, "shot_id")
    return await call(
        request,
        storage_takes.record_take,
        pid,
        sid,
        provider=payload.provider,
        model=payload.model,
        prompt=payload.prompt,
        status=payload.status,
        asset_id=route_id(payload.asset_id, "asset_id") if payload.asset_id else None,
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
    pid = route_id(production_id, "production_id")
    tid = route_id(take_id, "take_id")
    return await call(
        request,
        storage_takes.update_take,
        pid,
        tid,
        status=payload.status,
        score=payload.score,
        review_notes=payload.review_notes,
        asset_id=route_id(payload.asset_id, "asset_id") if payload.asset_id else None,
    )

"""Render, masters, review, notes and the changes made from them."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from shared_runtime.api_error_answers import ApiProblem

from ... import (
    job_keeper,
    object_store,
    render_client,
    storage_assets,
    storage_job_views,
    storage_jobs,
    studio_changes,
    studio_generation,
    studio_media,
    studio_qc,
    studio_render,
    studio_screening,
    work_pools,
)
from ... import storage_productions as sp
from ...auth import AuthContext
from ...job_keeper import Held
from ...studio import production_records as pr
from .._deps import INTERNAL_AUTH_DEP, MUTATION_AUTH_DEP
from ._jobs import (
    NO_WAIT_DEP,
    claim,
    failure_message,
    media_clients,
    run_step,
    running_kind,
    start_run,
    step_problem,
)
from ._shared import ONE_MODE_DEP, call, route_id, with_vault

LOGGER = logging.getLogger(__name__)

router = APIRouter()

_PLAYABLE_KINDS = frozenset({"master", "video", "image", "voice", "music", "caption"})


class RenderRequest(BaseModel):
    # Render shots that lost their footage as gaps instead of refusing.
    allow_gaps: bool = False
    wait: bool = False


class ActReviewRequest(BaseModel):
    decision: str = Field(pattern="^(approve|changes)$")
    notes: str = Field(default="", max_length=4000)
    # Accepted from older callers and not used: the key says who decided.
    reviewer: str = Field(default="", max_length=120)


class ReviewRequest(BaseModel):
    decision: str = Field(pattern="^(approve|changes)$")
    notes: str = Field(default="", max_length=4000)
    # Accepted from older callers and not used: the key says who decided.
    reviewer: str = Field(default="", max_length=120)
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


@router.post("/internal/productions/{production_id}/render", status_code=202)
async def start_render(
    request: Request,
    production_id: str,
    payload: RenderRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Cut the shots into one master per shape. Runs in the background unless ``wait``."""
    pid = route_id(production_id, "production_id")
    production = await call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    try:
        client = render_client.default_client()
    except render_client.RenderUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    settings = request.app.state.settings

    async def _run() -> dict[str, Any]:
        return await studio_render.run_render(
            settings, pid, client=client, allow_gaps=payload.allow_gaps
        )

    if not payload.wait and production["status"] not in {"in_production", "in_review"}:
        raise HTTPException(
            status_code=409, detail=f"a {production['status']} production cannot be rendered"
        )
    asked = {"allow_gaps": payload.allow_gaps}
    held = await claim(request.app, pid, "render", asked)
    return await start_run(request, held, payload.wait, "render", _run)


@router.get("/internal/productions/{production_id}/render")
async def get_render(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """The last render report and whether a render is running now."""
    pid = route_id(production_id, "production_id")
    running = await running_kind(request, pid) == "render"  # before the report, as in get_shoot
    production = await call(request, sp.get_production, pid)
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
    pid = route_id(production_id, "production_id")
    production = await call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    masters = await call(request, storage_assets.list_assets, pid, kind="master", limit=None)
    masters.sort(key=lambda a: str(a.get("created_at") or ""), reverse=True)
    images = await call(request, storage_assets.list_assets, pid, kind="image", limit=None)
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


@router.get("/internal/productions/{production_id}/assets/{asset_id}/content")
async def get_asset_content(
    request: Request,
    production_id: str,
    asset_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> Response:
    """The stored bytes of one asset, or the ``Range`` a player asks for, as a stream."""
    pid = route_id(production_id, "production_id")
    aid = route_id(asset_id, "asset_id")
    asset = await call(request, storage_assets.get_asset, pid, aid)
    if asset is None or asset.get("kind") not in _PLAYABLE_KINDS:
        raise HTTPException(status_code=404, detail="asset not found")
    headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "private, max-age=300",
        "X-Content-Type-Options": "nosniff",
    }
    try:
        media = await work_pools.media(
            studio_media.open_media,
            request.app.state.settings,
            str(asset["uri"]),
            request.headers.get("range"),
        )
    except pr.ProductionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except object_store.RangeNotSatisfiable as exc:
        raise ApiProblem(
            416,
            "the file ends before that range",
            code="range_past_the_end",
            headers={**headers, "Content-Range": f"bytes */{exc.size}"},
        ) from exc
    except Exception as exc:
        LOGGER.warning("could not open asset %s of %s", aid, pid, exc_info=True)
        raise ApiProblem(503, "object storage unavailable", code="media_store_unavailable") from exc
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

    pid = route_id(production_id, "production_id")
    aid = route_id(asset_id, "asset_id")
    masters = await call(request, storage_assets.list_assets, pid, kind="master", limit=None)
    master = next((m for m in masters if m["asset_id"] == aid), None)
    record = ((master or {}).get("metadata") or {}).get("provenance") or {}
    if not record.get("manifest_uri"):
        raise HTTPException(status_code=404, detail="no provenance for this master")
    try:
        body = await work_pools.media(
            studio_media.load_bytes, request.app.state.settings, str(record["manifest_uri"])
        )
    except pr.ProductionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise ApiProblem(503, "object storage unavailable", code="media_store_unavailable") from exc
    return {"manifest_sha256": record.get("manifest_sha256"), "manifest": json.loads(body)}


@router.post("/internal/productions/{production_id}/review")
async def review_production(
    request: Request,
    production_id: str,
    payload: ReviewRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Screening: approve the cut (delivered) or send it back with notes."""
    pid = route_id(production_id, "production_id")
    return await call(
        request,
        studio_screening.record_review,
        pid,
        decision=payload.decision,
        notes=payload.notes,
        master_asset_id=payload.master_asset_id,
    )


@router.get("/internal/productions/{production_id}/changes")
async def get_changes(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """The notes still open, the plan that waits for an answer and what is left to spend."""
    pid = route_id(production_id, "production_id")
    busy = await running_kind(request, pid)  # before the report, as in get_shoot
    current = await call(request, studio_changes.state, pid)
    problem = None if busy else await call(request, storage_job_views.broken_step, pid)
    return {**current, "busy": busy, "step_problem": step_problem(current["status"], problem)}


@router.post("/internal/productions/{production_id}/changes", dependencies=[ONE_MODE_DEP])
async def plan_changes(
    request: Request,
    production_id: str,
    payload: ChangePlanRequest,
    no_wait: bool = NO_WAIT_DEP,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> Any:
    """Turn the open screening notes into a priced plan. Nothing is changed or generated yet."""
    pid = route_id(production_id, "production_id")
    try:
        registry = studio_generation.registry_for(payload.vault)
    except LookupError as exc:
        raise HTTPException(status_code=503, detail=str(exc).strip("'\"")) from exc

    async def read_notes() -> None:
        if payload.notes.strip():
            await call(request, studio_changes.add_note, pid, payload.notes)
        await with_vault(
            payload.vault,
            lambda: studio_changes.make_plan(request.app.state.settings, pid, registry),
        )

    asked = {"notes": payload.notes} if payload.notes.strip() else None
    try:
        started = await run_step(request, pid, "notes", no_wait, read_notes, asked)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
    except pr.ProductionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if started:
        return started
    current = await call(request, studio_changes.state, pid)
    return {**current, "busy": None, "step_problem": None}


async def _agreed(request: Request, held: Held, payload: ApplyChangesRequest) -> dict[str, Any]:
    """Store the agreed changes. The job goes on as the run; it ends here if that fails."""
    keeper = job_keeper.keeper(request.app)
    pid = str(held.job.production_id)
    try:
        applied = await call(request, studio_changes.agree, pid, payload.plan_id, payload.items)
        held.job = await call(request, storage_jobs.continue_as, held.job, "pipeline")
    except asyncio.CancelledError:
        await keeper.end_cancelled(held)
        raise
    except Exception as exc:
        await keeper.end(held, "failed", failure_message(exc))
        raise
    return applied


@router.post(
    "/internal/productions/{production_id}/apply-changes",
    status_code=202,
    dependencies=[ONE_MODE_DEP],
)
async def apply_changes(
    request: Request,
    production_id: str,
    payload: ApplyChangesRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Make the agreed changes, inside the approved cap, and run the studio to a new cut."""
    pid = route_id(production_id, "production_id")
    registry, client = media_clients(payload.vault)
    settings = request.app.state.settings
    # One hold for the changes and the run they lead to, so no other job gets in between.
    held = await claim(request.app, pid, "notes")
    applied = await _agreed(request, held, payload)
    run = await start_run(
        request,
        held,
        payload.wait,
        "pipeline",
        lambda: with_vault(
            payload.vault,
            lambda: studio_qc.run_production(
                settings, pid, payload.vault, registry=registry, client=client
            ),
        ),
    )
    return {**run, "agreed_usd": applied["agreed_usd"], "skipped": applied["skipped"]}


@router.get("/internal/productions/{production_id}/acts")
async def get_act_screenings(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """Each act's newest master, the decision on it, and the trailer."""
    pid = route_id(production_id, "production_id")
    production = await call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    acts = await call(request, studio_screening.act_screenings, production)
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
    pid = route_id(production_id, "production_id")
    if act < 1 or act > 20:
        raise HTTPException(status_code=422, detail="act must be between 1 and 20")
    return await call(
        request,
        studio_screening.record_act_review,
        pid,
        act,
        decision=payload.decision,
        notes=payload.notes,
    )

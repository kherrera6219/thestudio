"""What a production leaves behind: bible, status sheet, records, benchmark and cleanup."""

from __future__ import annotations

from contextlib import nullcontext
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ... import (
    job_keeper,
    readiness,
    sample_mode,
    storage_assets,
    storage_audit,
    storage_benchmark,
    storage_job_views,
    storage_jobs,
    storage_shots,
    studio_benchmark,
    studio_storage,
)
from ... import storage_productions as sp
from ...auth import AuthContext
from ...studio import art, creative_record, status_sheet, storage_policy
from ...studio import bible as story_bible
from ...studio.direction import directed_brief
from .._deps import INTERNAL_AUTH_DEP, MUTATION_AUTH_DEP
from ._jobs import NO_WAIT_DEP, holding, run_step
from ._shared import call, route_id, with_vault

router = APIRouter()


class CleanupRequest(BaseModel):
    # Preview by default: deleting media cannot be undone.
    dry_run: bool = True


class BenchmarkRequest(BaseModel):
    label: str = Field(default="", max_length=120)
    keys: list[str] = Field(default_factory=list, max_length=20)
    vault: dict[str, str] = Field(
        default_factory=dict, description="per-request provider keys; never stored"
    )


@router.post("/internal/studio/benchmark")
async def run_studio_benchmark(
    request: Request,
    payload: BenchmarkRequest,
    no_wait: bool = NO_WAIT_DEP,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> Any:
    """Write and score the fixed test briefs, store the run, compare with the last one."""
    if sample_mode.active():
        raise HTTPException(
            status_code=409,
            detail="the studio is in sample mode, so there are no writing models to score",
        )
    await readiness.ensure_db_ready(request.app)
    asked = {"label": payload.label, "briefs": payload.keys or "all"}

    async def score() -> dict[str, Any]:
        await call(request, storage_audit.record, "benchmark_started", detail=asked)
        return await with_vault(
            payload.vault,
            lambda: studio_benchmark.run_benchmark(
                request.app.state.settings, label=payload.label, keys=payload.keys or None
            ),
        )

    try:
        return await run_step(request, None, storage_jobs.BENCHMARK, no_wait, score, asked)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc


@router.post("/internal/studio/benchmark/stop")
async def stop_benchmark(request: Request, _: AuthContext = MUTATION_AUTH_DEP) -> dict[str, Any]:
    """Make no more calls for the benchmark. It is not scored. 409 when none runs."""
    job = await call(request, storage_jobs.request_stop, None)
    if job is None:
        raise HTTPException(status_code=409, detail="no benchmark is running")
    if held := job_keeper.keeper(request.app).held.get(job["job_id"]):
        held.stop()
    return {"status": "stopping", "stop_requested_at": job["stop_requested_at"]}


@router.get("/internal/studio/benchmark")
async def list_studio_benchmarks(
    request: Request,
    limit: int = Query(default=10, ge=1, le=100),
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """Recent benchmark runs, newest first, and how the last one that was started stands."""
    job = await call(request, storage_job_views.last_benchmark)  # before the runs, as in get_shoot
    runs = await call(request, storage_benchmark.list_runs, limit=limit)
    last = job and {k: job[k] for k in ("status", "error", "started_at", "finished_at")}
    return {"runs": runs, "last_started": last}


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
    production is delivered or cancelled. Answers 409 instead of deleting while the
    storage settings have a mistake.
    """
    pid = route_id(production_id, "production_id")
    await readiness.ensure_db_ready(request.app)
    hold = nullcontext() if payload.dry_run else holding(request.app, pid, "cleanup")
    try:
        async with hold:
            return await studio_storage.run_cleanup(
                request.app.state.settings, pid, dry_run=payload.dry_run
            )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="production not found") from exc
    except storage_policy.PolicyInvalid as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/internal/productions/{production_id}/bible")
async def get_production_bible(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """The production's story and style bible, with each subject's reference images."""
    pid = route_id(production_id, "production_id")
    production = await call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    brief = directed_brief(production)
    images = await call(request, storage_assets.list_assets, pid, kind="image", limit=None)
    references = [
        a
        for a in images
        if a.get("role") in {"character_ref", "location_ref"} and not art.is_replaced(a)
    ]
    plan = await call(request, storage_shots.get_shot_plan, pid)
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
    pid = route_id(production_id, "production_id")
    production = await call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    progress = await call(request, storage_shots.production_progress, pid)
    return {"production_id": pid, **status_sheet.build_sheet(production, progress)}


@router.get("/internal/productions/{production_id}/creative-record")
async def get_creative_record(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """What a person decided about this film, in order, with dates and their own words."""
    pid = route_id(production_id, "production_id")
    production = await call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    scenes = await call(request, storage_shots.get_shot_plan, pid)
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
    candidates = await call(request, storage_assets.list_reference_assets, series=series.strip())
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

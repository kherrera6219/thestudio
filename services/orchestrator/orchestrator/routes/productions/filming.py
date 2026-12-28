"""The shoot, quality control, the whole production run and what it spends."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ... import (
    job_keeper,
    storage_jobs,
    storage_spend,
    studio_generation,
    studio_qc,
    studio_shoot,
)
from ... import storage_productions as sp
from ...auth import AuthContext
from ...studio import activity, changes
from .._deps import INTERNAL_AUTH_DEP, MUTATION_AUTH_DEP
from ._jobs import (
    claim,
    media_clients,
    running_kind,
    settle_notes_first,
    start_run,
)
from ._shared import ONE_MODE_DEP, call, route_id, with_vault
from .generation import _generation_guard

router = APIRouter()


class ProduceRequest(BaseModel):
    wait: bool = False
    # References to make again before the shoot, such as "character:pip".
    redo_references: list[str] = Field(default_factory=list, max_length=50)
    # References to film without, after they could not be made.
    film_without: list[str] = Field(default_factory=list, max_length=50)
    # Reference pictures (asset ids) to film with instead of the newest version.
    use_pictures: list[str] = Field(default_factory=list, max_length=50)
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
    # Reference pictures (asset ids) to film with instead of the newest version.
    use_pictures: list[str] = Field(default_factory=list, max_length=50)
    vault: dict[str, str] = Field(default_factory=dict)


def asked_for(payload: BaseModel) -> dict[str, Any]:
    """What a run was asked to do, to keep with its job. The keys stay out."""
    return payload.model_dump(exclude={"vault", "wait"}, exclude_defaults=True)


@router.post(
    "/internal/productions/{production_id}/shoot", status_code=202, dependencies=[ONE_MODE_DEP]
)
async def start_shoot(
    request: Request,
    production_id: str,
    payload: ShootRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Generate references, then a clip per shot. Runs in the background unless ``wait``."""
    pid = route_id(production_id, "production_id")
    production = _generation_guard(await call(request, sp.get_production, pid))
    if production["status"] == "in_review":
        raise HTTPException(status_code=409, detail="the production is in review")
    settle_notes_first(production)
    try:
        studio_generation.registry_for(payload.vault)
    except LookupError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    settings = request.app.state.settings
    held = await claim(request.app, pid, "shoot", asked_for(payload))

    async def _run() -> dict[str, Any]:
        return await studio_shoot.run_shoot(
            settings,
            pid,
            payload.vault,
            max_parallel=payload.max_parallel,
            redo_references=payload.redo_references,
            film_without=payload.film_without,
            use_pictures=payload.use_pictures,
            retry_rejected=True,
        )

    return await start_run(request, held, payload.wait, "shoot", _run)


@router.get("/internal/productions/{production_id}/shoot")
async def get_shoot(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """The last shoot report and whether a shoot is running now."""
    pid = route_id(production_id, "production_id")
    # Looked up before the report, so a shoot that ends meanwhile is never shown as
    # finished with the report it had before.
    running = await running_kind(request, pid) == "shoot"
    production = await call(request, sp.get_production, pid)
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
    await call(request, storage_spend.settle_interrupted)
    return await call(request, storage_spend.spend_summary, period)


@router.post(
    "/internal/productions/{production_id}/qc", status_code=202, dependencies=[ONE_MODE_DEP]
)
async def start_qc(
    request: Request,
    production_id: str,
    payload: ProduceRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Creative QC every shot and regenerate the failures."""
    pid = route_id(production_id, "production_id")
    production = await call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    if production["status"] != "in_production":
        raise HTTPException(status_code=409, detail="QC runs while the production is shooting")
    registry, client = media_clients(payload.vault)
    settings = request.app.state.settings
    return await start_run(
        request,
        await claim(request.app, pid, "qc"),
        payload.wait,
        "qc",
        lambda: with_vault(
            payload.vault,
            lambda: studio_qc.run_qc(
                settings, pid, payload.vault, client=client, registry=registry
            ),
        ),
    )


@router.post(
    "/internal/productions/{production_id}/produce", status_code=202, dependencies=[ONE_MODE_DEP]
)
async def start_production_run(
    request: Request,
    production_id: str,
    payload: ProduceRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Run the studio on a locked brief: shoot, QC with redos, render. Stops for decisions."""
    pid = route_id(production_id, "production_id")
    production = _generation_guard(await call(request, sp.get_production, pid))
    if production["status"] == "in_review":
        raise HTTPException(status_code=409, detail="the production is in review")
    settle_notes_first(production)
    registry, client = media_clients(payload.vault)
    settings = request.app.state.settings
    return await start_run(
        request,
        await claim(request.app, pid, "pipeline", asked_for(payload)),
        payload.wait,
        "pipeline",
        lambda: with_vault(
            payload.vault,
            lambda: studio_qc.run_production(
                settings,
                pid,
                payload.vault,
                registry=registry,
                client=client,
                redo_references=payload.redo_references,
                film_without=payload.film_without,
                use_pictures=payload.use_pictures,
            ),
        ),
    )


class StopRequest(BaseModel):
    # Do not wait for clips that were already sent either: they are lost, and count at their
    # estimate.
    now: bool = False
    # Accepted from older callers and not used: the key says who asked.
    requested_by: str = Field(default="", max_length=160)


@router.post("/internal/productions/{production_id}/stop")
async def stop_job(
    request: Request,
    production_id: str,
    payload: StopRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Stop what runs on a production: nothing new starts, and what was sent is still kept.

    Asking again changes nothing; ``now`` after a plain stop ends the waiting too. 409 when
    nothing runs.
    """
    pid = route_id(production_id, "production_id")
    job = await call(
        request,
        storage_jobs.request_stop,
        pid,
        now=payload.now,
        step=activity.doing(pid),
    )
    if job is None:
        if await call(request, sp.get_production, pid) is None:
            raise HTTPException(status_code=404, detail="production not found")
        raise HTTPException(status_code=409, detail="nothing is running on this production")
    # At once when it runs here; another process looks every two seconds.
    if held := job_keeper.keeper(request.app).held.get(job["job_id"]):
        held.stop(job["stop_now"])
    return {
        "production_id": pid,
        "status": "stopping",
        "kind": job["kind"],
        "step": job["step"],
        "started_at": job["started_at"],
        "stop_requested_at": job["stop_requested_at"],
        "stop_now": job["stop_now"],
        "requested_by": job["stop_requested_by"],
        "waiting_for": job["stop_open_orders"],
    }


@router.get("/internal/productions/{production_id}/produce")
async def get_production_run(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """Where the studio's run stands: the last pipeline, QC and render reports."""
    pid = route_id(production_id, "production_id")
    # Before the report, as in get_shoot.
    running = await running_kind(request, pid) in {"pipeline", "qc"}
    production = await call(request, sp.get_production, pid)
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

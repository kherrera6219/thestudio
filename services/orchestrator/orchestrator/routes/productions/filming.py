"""The shoot, quality control, the whole production run and what it spends."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ... import storage_productions as sp
from ... import (
    storage_spend,
    studio_generation,
    studio_qc,
    studio_shoot,
)
from ...auth import AuthContext
from ...studio import changes
from ...studio import production_records as pr
from .._deps import INTERNAL_AUTH_DEP, MUTATION_AUTH_DEP
from ._jobs import (
    claim,
    in_background,
    media_clients,
    pipeline_tasks,
    release_claim,
    settle_notes_first,
    shoot_tasks,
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
    tasks = shoot_tasks(request.app)
    try:
        studio_generation.registry_for(payload.vault)
    except LookupError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    settings = request.app.state.settings
    claim(request.app, pid, "shoot")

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
            release_claim(request.app, pid, "shoot")
        return {"production_id": pid, "running": False, **report}

    tasks[pid] = in_background(request.app, pid, "shoot", _run)
    return {"production_id": pid, "running": True, "status": "started"}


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
    task = shoot_tasks(request.app).get(pid)
    running = bool(task is not None and not task.done())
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
        pid,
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
        pid,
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
            ),
        ),
    )


@router.get("/internal/productions/{production_id}/produce")
async def get_production_run(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """Where the studio's run stands: the last pipeline, QC and render reports."""
    pid = route_id(production_id, "production_id")
    task = pipeline_tasks(request.app).get(pid)  # before the report, as in get_shoot
    running = bool(task is not None and not task.done())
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

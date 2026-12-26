from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from shared_runtime import reference

from .. import (
    heartbeat_service,
    job_keeper,
    readiness,
    storage_job_views,
    storage_jobs,
    storage_upkeep,
    studio_backup,
    studio_maintenance,
    studio_restore_test,
    work_pools,
)
from ..auth import AuthContext
from ..job_fence import Job
from ..llm_delegation import get_provider_health_summary
from ..models import (
    AgentHeartbeatUpsert,
)
from ._deps import INTERNAL_AUTH_DEP, MAINTENANCE_AUTH_DEP

LOGGER = logging.getLogger(__name__)

router = APIRouter()


@router.get("/internal/broker/provider-health")
async def get_broker_provider_health(_: AuthContext = INTERNAL_AUTH_DEP) -> dict[str, Any]:
    return get_provider_health_summary()


@router.post("/internal/agents/heartbeat")
async def upsert_agent_heartbeat(
    request: Request,
    payload: AgentHeartbeatUpsert,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    app = request.app
    await readiness.ensure_db_ready(app)
    return await heartbeat_service._upsert_agent_heartbeat(app, payload, emit_stream_event=True)


@router.get("/internal/prompt-registry", dependencies=[INTERNAL_AUTH_DEP])
async def get_prompt_registry() -> Any:
    """Return all registered versioned prompt assets."""
    from ..prompt_registry import list_prompts

    return {"prompts": list_prompts(), "count": len(list_prompts())}


@router.post("/internal/maintenance/diagnostics")
async def create_diagnostics(
    request: Request,
    _: AuthContext = MAINTENANCE_AUTH_DEP,
) -> dict[str, Any]:
    """A report for support, without secrets. The console saves it as a file."""
    from ..system_maintenance import diagnostic_report

    return await asyncio.to_thread(diagnostic_report, request.app.state.settings)


class RestoreRequest(BaseModel):
    """The backup to bring back, by the name the list gives."""

    name: str = Field(max_length=100)


async def _start_maintenance(
    app: Any,
    kind: str,
    work: Callable[[], Awaitable[dict[str, Any]]],
    task: studio_maintenance.Task | None = None,
) -> dict[str, Any]:
    """Run a backup, a restore or a restore test in the background, one at a time."""
    try:
        app.state.maintenance_task = await studio_maintenance.begin(
            app, kind, work, task=task, anyway=True
        )
    except job_keeper.ShuttingDown as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except storage_jobs.JobBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "kind": kind,
        "status": "running",
        "result": None,
        "error": None,
        "request_id": reference.current.get(),
    }


# Settings shows these somewhere else, or not at all.
_NOT_SHOWN = {storage_jobs.UPKEEP, storage_jobs.BENCHMARK}


def _held_here(app: Any) -> list[Job]:
    """The work on the whole studio that this process does right now."""
    held = job_keeper.keeper(app).held.values()
    return [h.job for h in held if not h.job.production_id]


async def _maintenance_job(app: Any) -> dict[str, Any] | None:
    """The backup, restore or restore test that runs, or that ran last."""
    # One that runs here is answered from memory: a restore holds every table for a while.
    here = [job for job in _held_here(app) if job.kind not in _NOT_SHOWN]
    if here:
        return {
            "kind": here[0].kind,
            "status": "running",
            "result": None,
            "error": None,
            "request_id": here[0].request_id,
        }
    job = await asyncio.to_thread(storage_job_views.last_maintenance, app.state.settings)
    if job is None:
        return None
    status = "failed" if job["status"] in {"interrupted", "stopped"} else job["status"]
    return {
        "kind": job["kind"],
        "status": status,
        "result": job["result"],
        "error": job["error"],
        "request_id": job["request_id"] or "",
    }


@router.get("/internal/maintenance/backups")
async def list_backups(request: Request, _: AuthContext = MAINTENANCE_AUTH_DEP) -> dict[str, Any]:
    """The backups on this PC, and the backup or restore that ran last."""
    return {
        "folder": studio_backup.shown_folder(),
        "backups": await work_pools.maintenance(studio_backup.list_backups),
        "job": await _maintenance_job(request.app),
    }


@router.post("/internal/maintenance/backup", status_code=202)
async def trigger_backup(request: Request, _: AuthContext = MAINTENANCE_AUTH_DEP) -> dict[str, Any]:
    """Start copying the database and all media to the backup folder."""
    app = request.app
    return await _start_maintenance(
        app,
        "backup",
        lambda: work_pools.maintenance(studio_backup.create_backup, app.state.settings),
    )


@router.post("/internal/maintenance/restore", status_code=202)
async def trigger_restore(
    request: Request, payload: RestoreRequest, _: AuthContext = MAINTENANCE_AUTH_DEP
) -> dict[str, Any]:
    """Start bringing the studio back to a backup. Nothing else may be running."""
    app = request.app
    return await _start_maintenance(
        app,
        "restore",
        lambda: work_pools.maintenance(
            studio_backup.restore_backup, app.state.settings, payload.name
        ),
    )


@router.post("/internal/maintenance/restore-test", status_code=202)
async def trigger_restore_test(
    request: Request, _: AuthContext = MAINTENANCE_AUTH_DEP
) -> dict[str, Any]:
    """Start restoring the newest backup into a database of its own, and drop that again."""
    app = request.app
    return await _start_maintenance(
        app,
        "restore_test",
        lambda: work_pools.maintenance(studio_restore_test.run, app.state.settings),
        task=studio_maintenance.RESTORE_TEST,
    )


@router.get("/internal/maintenance/upkeep")
async def get_upkeep(request: Request, _: AuthContext = MAINTENANCE_AUTH_DEP) -> dict[str, Any]:
    """What the studio does by itself: when it last worked, what failed and what is next."""
    app = request.app
    return await asyncio.to_thread(
        studio_maintenance.overview,
        app.state.settings,
        restoring=any(job.kind == storage_jobs.RESTORE for job in _held_here(app)),
    )


class MediaCleanupRequest(BaseModel):
    """Whether media that finished films no longer use is deleted, and after how many days."""

    enabled: bool
    days: int = Field(ge=1, le=storage_upkeep.MAX_CLEANUP_DAYS)


@router.get("/internal/maintenance/media-cleanup")
async def preview_media_cleanup(
    request: Request,
    days: int = Query(
        default=storage_upkeep.DEFAULT_CLEANUP_DAYS, ge=1, le=storage_upkeep.MAX_CLEANUP_DAYS
    ),
    _: AuthContext = MAINTENANCE_AUTH_DEP,
) -> dict[str, Any]:
    """Exactly the files that the automatic clean-up would delete now. Deletes nothing."""
    return await asyncio.to_thread(
        studio_maintenance.cleanup_preview, request.app.state.settings, days
    )


@router.post("/internal/maintenance/media-cleanup")
async def choose_media_cleanup(
    request: Request, payload: MediaCleanupRequest, _: AuthContext = MAINTENANCE_AUTH_DEP
) -> dict[str, Any]:
    """Switch the automatic clean-up on or off. The first one is a day later."""
    return await asyncio.to_thread(
        storage_upkeep.choose_cleanup,
        request.app.state.settings,
        enabled=payload.enabled,
        days=payload.days,
        first_after=studio_maintenance.DAILY,
    )

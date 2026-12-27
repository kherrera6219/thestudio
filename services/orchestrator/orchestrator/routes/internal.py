from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import job_keeper, storage_jobs, studio_backup, work_pools
from ..auth import AuthContext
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
    import orchestrator.main as _main

    app = request.app
    await _main._ensure_db_ready(app)
    return await _main._upsert_agent_heartbeat(app, payload, emit_stream_event=True)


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
    app: Any, kind: str, work: Callable[[], dict[str, Any]]
) -> dict[str, Any]:
    """Run a backup or a restore in the background, one at a time."""
    keeper = job_keeper.keeper(app)
    try:
        held = await keeper.claim(None, kind)
    except job_keeper.ShuttingDown as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except storage_jobs.JobBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    async def _run() -> None:
        try:
            result = await work_pools.maintenance(work)
        except asyncio.CancelledError:
            await keeper.end_cancelled(held)
            raise
        except Exception as exc:
            LOGGER.exception("the %s failed", kind)
            error = (
                str(exc)
                if isinstance(exc, studio_backup.BackupError)
                else f"the {kind} stopped ({type(exc).__name__}); the service log has details"
            )
            await keeper.end(held, "failed", error)
        else:
            await keeper.end(held, "finished", result=result)

    held.task = asyncio.create_task(_run(), name=f"studio-{kind}")
    app.state.maintenance_task = held.task
    return {"kind": kind, "status": "running", "result": None, "error": None}


async def _maintenance_job(app: Any) -> dict[str, Any] | None:
    """The backup or restore that runs, or that ran last."""
    # One that runs here is answered from memory: a restore holds every table for a while.
    here = [h.job.kind for h in job_keeper.keeper(app).held.values() if not h.job.production_id]
    if here:
        return {"kind": here[0], "status": "running", "result": None, "error": None}
    job = await asyncio.to_thread(storage_jobs.last_maintenance, app.state.settings)
    if job is None:
        return None
    status = "failed" if job["status"] in {"interrupted", "stopped"} else job["status"]
    return {
        "kind": job["kind"],
        "status": status,
        "result": job["result"],
        "error": job["error"],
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
        app, "backup", lambda: studio_backup.create_backup(app.state.settings)
    )


@router.post("/internal/maintenance/restore", status_code=202)
async def trigger_restore(
    request: Request, payload: RestoreRequest, _: AuthContext = MAINTENANCE_AUTH_DEP
) -> dict[str, Any]:
    """Start bringing the studio back to a backup. Nothing else may be running."""
    app = request.app
    return await _start_maintenance(
        app, "restore", lambda: studio_backup.restore_backup(app.state.settings, payload.name)
    )

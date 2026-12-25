from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import studio_backup
from ..auth import AuthContext
from ..llm_delegation import get_provider_health_summary
from ..models import (
    AgentHeartbeatUpsert,
)
from ._deps import INTERNAL_AUTH_DEP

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
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """Generate a sanitized diagnostic bundle."""
    from ..system_maintenance import get_maintenance_manager

    manager = get_maintenance_manager(request.app)
    path = await manager.create_diagnostic_bundle()
    return {"ok": True, "bundle_path": path}


class RestoreRequest(BaseModel):
    """The backup to bring back, by the name the list gives."""

    name: str = Field(max_length=100)


def _start_maintenance(app: Any, kind: str, work: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """Run a backup or a restore in the background, one at a time."""
    current = getattr(app.state, "maintenance_job", None)
    if current and current["status"] == "running":
        raise HTTPException(status_code=409, detail=f"a {current['kind']} is already running")
    job: dict[str, Any] = {"kind": kind, "status": "running", "result": None, "error": None}
    app.state.maintenance_job = job

    async def _run() -> None:
        try:
            job["result"] = await asyncio.to_thread(work)
            job["status"] = "finished"
        except Exception as exc:
            LOGGER.exception("the %s failed", kind)
            job["error"] = (
                str(exc)
                if isinstance(exc, studio_backup.BackupError)
                else f"the {kind} stopped ({type(exc).__name__}); the service log has details"
            )
            job["status"] = "failed"

    app.state.maintenance_task = asyncio.create_task(_run(), name=f"studio-{kind}")
    return dict(job)


@router.get("/internal/maintenance/backups")
async def list_backups(request: Request, _: AuthContext = INTERNAL_AUTH_DEP) -> dict[str, Any]:
    """The backups on this PC, and the backup or restore that ran last."""
    return {
        "folder": studio_backup.shown_folder(),
        "backups": await asyncio.to_thread(studio_backup.list_backups),
        "job": getattr(request.app.state, "maintenance_job", None),
    }


@router.post("/internal/maintenance/backup", status_code=202)
async def trigger_backup(request: Request, _: AuthContext = INTERNAL_AUTH_DEP) -> dict[str, Any]:
    """Start copying the database and all media to the backup folder."""
    app = request.app
    return _start_maintenance(
        app, "backup", lambda: studio_backup.create_backup(app.state.settings)
    )


@router.post("/internal/maintenance/restore", status_code=202)
async def trigger_restore(
    request: Request, payload: RestoreRequest, _: AuthContext = INTERNAL_AUTH_DEP
) -> dict[str, Any]:
    """Start bringing the studio back to a backup. Nothing else may be running."""
    app = request.app
    if getattr(app.state, "studio_busy", None):
        raise HTTPException(
            status_code=409, detail="a production is still being worked on; restore when it is done"
        )
    return _start_maintenance(
        app, "restore", lambda: studio_backup.restore_backup(app.state.settings, payload.name)
    )

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request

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


@router.post("/internal/maintenance/backup")
async def trigger_backup(
    request: Request,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """Trigger a full stateful backup."""
    from ..system_maintenance import get_maintenance_manager

    manager = get_maintenance_manager(request.app)
    path = await manager.run_full_backup()
    if path.startswith("ERROR"):
        raise HTTPException(status_code=500, detail=path)
    return {"ok": True, "backup_path": path}

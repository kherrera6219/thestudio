"""What the health checks of Docker, the gateway and Prometheus ask."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from shared_runtime.api_error_answers import ApiProblem

from .. import object_store, readiness, storage
from ..agent_registry import active_roster
from ..llm_delegation.health import get_provider_preflight_status
from ..runtime import redis_answers

LOGGER = logging.getLogger(__name__)

router = APIRouter()


@router.get("/health")
async def health(request: Request) -> dict[str, Any]:
    app = request.app
    readiness.initialize_app_state(app)
    redis_ready, db_ready = await readiness.ensure_runtime_ready(app)
    redis_client = getattr(app.state, "redis", None)
    agent_heartbeat_task = getattr(app.state, "agent_heartbeat_task", None)

    redis_healthy = False
    if redis_ready and redis_client is not None:
        redis_healthy = await redis_answers(redis_client)

    object_storage_ready, jaeger_ready = await asyncio.gather(
        readiness.probe_object_storage(app.state.settings),
        readiness.probe_jaeger_ready(),
    )

    # Cross-reference the active roster against recent heartbeats so missing agents
    # are visible at the /health endpoint rather than only surfacing when a production stalls.
    agents_with_heartbeat: list[str] = []
    agents_missing_heartbeat: list[str] = []
    if db_ready:
        try:
            heartbeats = await asyncio.to_thread(
                storage.list_agent_heartbeats, app.state.settings, limit=200
            )
            live_ids = {str(h.get("agent_id", "")) for h in heartbeats if isinstance(h, dict)}
            for _agent in active_roster():
                if _agent.agent_id in live_ids:
                    agents_with_heartbeat.append(_agent.agent_id)
                else:
                    agents_missing_heartbeat.append(_agent.agent_id)
            if agents_missing_heartbeat:
                LOGGER.debug(
                    "health check: %d/%d agents have no recent heartbeat: %s",
                    len(agents_missing_heartbeat),
                    len(active_roster()),
                    agents_missing_heartbeat[:10],
                )
        except Exception as exc:
            LOGGER.debug("health check: agent heartbeat query failed: %s", exc)

    return {
        "ok": True,
        "service": "orchestrator",
        "redis_healthy": redis_healthy,
        "db_ready": db_ready,
        "object_storage_ready": object_storage_ready,
        # Reachability and compliance capability are separate facts: the bucket can
        # be perfectly reachable and still be unable to hold a legal hold, in which
        # case every failed-audit artifact is refused. Reported alongside rather
        # than folded into object_storage_ready so neither masks the other.
        "object_storage_object_lock_ready": object_store.object_lock_ready(app.state.settings),
        "object_storage_endpoint": app.state.settings.object_storage_endpoint
        if app.state.settings.object_storage_enabled
        else None,
        "jaeger_ready": jaeger_ready,
        "agent_heartbeat_task_running": bool(
            agent_heartbeat_task is not None and not agent_heartbeat_task.done()
        ),
        "protocol_ready": bool(getattr(app.state, "protocol_ready", False)),
        "protocol_error": getattr(app.state, "protocol_error", None),
        "provider_preflight": get_provider_preflight_status(),
        "agents_total": len(active_roster()),
        "agents_with_heartbeat": len(agents_with_heartbeat),
        "agents_missing_heartbeat": len(agents_missing_heartbeat),
        "agents_missing_ids": agents_missing_heartbeat if agents_missing_heartbeat else None,
    }


@router.get("/livez")
async def livez(request: Request) -> dict[str, Any]:
    """Liveness probe — returns 200 as soon as the process can serve a request.

    This is the signal the Docker healthcheck and the ``depends_on`` chain gate
    on. Unlike ``/health`` — which additionally issues live readiness probes to
    object storage and tracing plus several DB
    queries, making it slow under cold-start contention and prone to exceeding
    the healthcheck timeout — ``/livez`` performs no blocking probes. It only
    reflects cached core-dependency state. ``/health`` and ``/readyz`` keep their
    full payloads; ``/readyz`` remains the strict readiness signal that gates on
    optional-backend reachability.
    """
    app = request.app
    readiness.initialize_app_state(app)
    return {
        "ok": True,
        "service": "orchestrator",
        "live": True,
        "db_ready": bool(getattr(app.state, "db_ready", False)),
        "redis_ready": bool(getattr(app.state, "redis_ready", False)),
    }


@router.get("/readyz")
async def readyz(request: Request) -> dict[str, Any]:
    app = request.app
    readiness.initialize_app_state(app)
    object_storage_ready = await readiness.probe_object_storage(app.state.settings)
    # Last, so the answer is as fresh as the checks every two seconds allow.
    redis_ready, db_ready = await readiness.ensure_runtime_ready(app)
    protocol_ready = bool(getattr(app.state, "protocol_ready", False))
    provider_preflight = get_provider_preflight_status()
    provider_preflight_ready = bool(provider_preflight.get("any_provider_ready", False))
    provider_preflight_required = bool(
        getattr(app.state.settings, "provider_preflight_required", False)
    )
    ready = redis_ready and db_ready and protocol_ready
    if provider_preflight_required:
        ready = ready and provider_preflight_ready
    if app.state.settings.object_storage_enabled:
        ready = ready and bool(object_storage_ready)
    if not ready:
        raise ApiProblem(
            503,
            code="not_ready",
            detail={
                "ready": False,
                "service": "orchestrator",
                "redis_ready": redis_ready,
                "db_ready": db_ready,
                "object_storage_ready": object_storage_ready,
                "protocol_ready": protocol_ready,
                "provider_preflight_ready": provider_preflight_ready,
                "provider_preflight_required": provider_preflight_required,
                "provider_preflight": provider_preflight,
            },
        )

    return {
        "ready": True,
        "service": "orchestrator",
        "redis_ready": redis_ready,
        "db_ready": db_ready,
        "object_storage_ready": object_storage_ready,
        # Deliberately not folded into `ready` above: a bucket without Object Lock
        # is a compliance misconfiguration, not an unhealthy process, and taking
        # the orchestrator out of rotation for it would be a worse outage than the
        # one it reports. Visible here, plus an ERROR log and a Prometheus gauge.
        "object_storage_object_lock_ready": object_store.object_lock_ready(app.state.settings),
        "protocol_ready": protocol_ready,
        "provider_preflight_ready": provider_preflight_ready,
        "provider_preflight_required": provider_preflight_required,
        "provider_preflight": provider_preflight,
    }


@router.get("/metrics")
async def metrics() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

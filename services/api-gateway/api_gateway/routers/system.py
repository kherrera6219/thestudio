"""System routes: health, readyz, metrics, and index."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import APIRouter, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from shared_runtime.api_answers import CheckedRoute
from shared_runtime.api_error_answers import ApiProblem
from shared_runtime.version import build_info


def build_system_router(
    *,
    dependency_status_fn: Callable[[], Coroutine[Any, Any, dict[str, bool]]],
    health_payload_fn: Callable[[dict[str, bool]], dict[str, Any]],
) -> APIRouter:
    router = APIRouter(tags=["system"], route_class=CheckedRoute)

    @router.get("/health")
    async def health() -> dict[str, Any]:
        dependency_status = await dependency_status_fn()
        return health_payload_fn(dependency_status)

    @router.get("/readyz")
    async def readyz() -> dict[str, Any]:
        dependency_status = await dependency_status_fn()
        ready = all(dependency_status.values())
        if not ready:
            raise ApiProblem(
                503,
                code="not_ready",
                detail={
                    "ready": False,
                    "service": "api-gateway",
                    # So the desktop app can tell a short outage from a stopped studio.
                    **build_info(),
                    **dependency_status,
                },
            )
        return {
            "ready": True,
            "service": "api-gateway",
            # The desktop app restarts services whose version or build is not its own.
            **build_info(),
            **dependency_status,
        }

    @router.get("/metrics")
    async def metrics() -> Response:
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @router.get("/")
    def index() -> dict[str, str]:
        return {"name": "theStudio API Gateway", "status": "ready"}

    return router

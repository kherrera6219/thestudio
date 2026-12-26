"""Whether the orchestrator and Redis answer."""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx
from fastapi import FastAPI

from shared_runtime.version import build_info

from . import settings

LOGGER = logging.getLogger(__name__)


async def dependency_status(app: FastAPI) -> dict[str, bool]:
    redis_client = getattr(app.state, "redis", None)
    orchestrator_healthy = False
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            # Probe orchestrator liveness (/livez), not /health: /health issues
            # live readiness probes to optional backends and can be slow under
            # cold-start contention, which would make this gateway's own health
            # inherit that latency. /livez returns 200 as soon as the process can
            # serve. Deep readiness remains available via the orchestrator /readyz.
            response = await client.get(f"{settings.ORCHESTRATOR_URL}/livez")
            orchestrator_healthy = response.status_code == 200
    except httpx.RequestError as exc:
        LOGGER.warning("orchestrator liveness check failed: %s", exc)
        orchestrator_healthy = False

    redis_healthy = False
    if redis_client is not None:
        try:
            redis_healthy = bool(await redis_client.ping())
            app.state.redis_ready = redis_healthy
        except Exception as exc:
            LOGGER.warning("redis ping failed: %s", exc)
            redis_healthy = False
            app.state.redis_ready = False

    return {"orchestrator_healthy": orchestrator_healthy, "redis_healthy": redis_healthy}


_URL_CREDENTIAL_RE = re.compile(r"(?P<prefix>[a-zA-Z][a-zA-Z0-9+.\-]*://[^:@/]*):[^@/]*@")


def redact_url_credentials(url: str) -> str:
    """Mask any password embedded in a URL's userinfo so health/diagnostic
    output never leaks secrets (e.g. the Redis connection password)."""
    if not url:
        return url
    return _URL_CREDENTIAL_RE.sub(r"\g<prefix>:***@", url)


def health_payload(dependency_status: dict[str, bool]) -> dict[str, Any]:
    return {
        "ok": True,
        "service": "api-gateway",
        **build_info(),
        "orchestrator_url": settings.ORCHESTRATOR_URL,
        "orchestrator_healthy": dependency_status["orchestrator_healthy"],
        "redis_url": redact_url_credentials(settings.REDIS_URL),
        "redis_healthy": dependency_status["redis_healthy"],
        "intake_stream": settings.INTAKE_STREAM,
        "state_stream": settings.STATE_STREAM,
        "intake_topic": settings.INTAKE_TOPIC,
        "auth_mode": settings.AUTH_MODE,
        "oidc_role_required": settings.OIDC_REQUIRED_ROLE
        if settings.AUTH_MODE != "api_key"
        else None,
        "oidc_operator_role_required": (
            settings.OIDC_OPERATOR_ROLE
            if settings.AUTH_MODE != "api_key" and settings.OIDC_ENFORCE_OPERATOR_ROUTES
            else None
        ),
        "oidc_enforce_operator_routes": settings.OIDC_ENFORCE_OPERATOR_ROUTES,
    }

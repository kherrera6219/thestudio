"""Whether the orchestrator and Redis answer."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

import httpx
from fastapi import FastAPI

from shared_runtime import http_pool, reference
from shared_runtime.version import build_info

from . import settings

LOGGER = logging.getLogger(__name__)


REDIS_ANSWER_SECONDS = 2.0


async def _orchestrator_state() -> dict[str, bool]:
    """What the orchestrator last saw. It asks Redis and the database every two seconds."""
    try:
        connections = http_pool.shared("health")
        async with httpx.AsyncClient(timeout=8.0, transport=connections) as client:
            # /livez, not /health or /readyz: those wait for probes of object storage and
            # tracing, and this service's own health would inherit the delay. The
            # orchestrator's /readyz has the full list.
            response = await client.get(
                f"{settings.ORCHESTRATOR_URL}/livez", headers=reference.headers()
            )
        if response.status_code == 200:
            seen = response.json()
            return {
                "orchestrator": True,
                "database": seen.get("db_ready") is True,
                "redis": seen.get("redis_ready") is True,
            }
    except (httpx.RequestError, ValueError) as exc:
        LOGGER.warning("orchestrator liveness check failed: %s", exc)
    return {"orchestrator": False, "database": False, "redis": False}


async def _redis_answers(app: FastAPI) -> bool:
    redis_client = getattr(app.state, "redis", None)
    if redis_client is None:
        return False
    try:
        healthy = bool(await asyncio.wait_for(redis_client.ping(), REDIS_ANSWER_SECONDS))
    except Exception as exc:
        LOGGER.warning("redis ping failed: %s", type(exc).__name__)
        healthy = False
    app.state.redis_ready = healthy
    return healthy


async def dependency_status(app: FastAPI) -> dict[str, bool]:
    """Whether the orchestrator, its database and Redis (from both services) answer now."""
    seen, redis_healthy = await asyncio.gather(_orchestrator_state(), _redis_answers(app))
    return {
        "orchestrator_healthy": seen["orchestrator"],
        "database_healthy": seen["database"],
        # While the orchestrator is away, only this service's own ping counts.
        "redis_healthy": redis_healthy and (seen["redis"] or not seen["orchestrator"]),
    }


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

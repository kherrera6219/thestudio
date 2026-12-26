"""What happens to every request: metrics, audit log, rate limit and security headers."""

from __future__ import annotations

import asyncio
import functools
import hashlib
import hmac
import logging
import re
import time
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from starlette.routing import compile_path

from shared_runtime.audit_identity import clean_request_id
from shared_runtime.logging_config import audit_log

from . import auth, caller, gateway_metrics, rate_limit, settings
from .tracing import current_trace_id

try:
    from redis.exceptions import ConnectionError as RedisConnectionError
except ModuleNotFoundError:
    # Optional: the gateway runs without redis in minimal setups.
    RedisConnectionError = type(None)  # type: ignore[assignment,misc]  # never matched

LOGGER = logging.getLogger(__name__)
UNSTORABLE_TEXT = "The text has a character that can't be saved. Remove it and try again."


UNMATCHED = "(no such route)"


def _request_correlation_id(request: Request) -> str:
    """The caller's own request id when it is a plain token, else a new one."""
    return (
        clean_request_id(request.headers.get("x-request-id"))
        or clean_request_id(request.headers.get("x-correlation-id"))
        or uuid.uuid4().hex
    )


@functools.lru_cache(maxsize=4)
def _described_paths(app: FastAPI) -> list[tuple[re.Pattern[str], str]]:
    return [(compile_path(path)[0], path) for path in app.openapi()["paths"]]


def _route_template(request: Request) -> str:
    """The route's pattern, never the path itself: an unknown path can hold anything."""
    route = request.scope.get("route")
    if route is None:
        # Refused before it was routed, for example by the rate limit.
        for pattern, template in _described_paths(request.app):
            if pattern.match(request.url.path):
                return template
    return getattr(route, "path", None) or UNMATCHED


def _client_pseudonym(request: Request) -> str:
    """The same address gives the same value, and without the key it cannot be found by trying
    every address, as a plain hash could."""
    key = settings.RATE_LIMIT_HMAC_KEY
    if key == b"ratelimit-default" and settings.INTERNAL_SERVICE_API_KEY:
        key = settings.INTERNAL_SERVICE_API_KEY.encode()  # that default is well known
    message = f"audit-client|{rate_limit.client_address(request)}".encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()[:16]


async def request_metrics_and_audit(request: Request, call_next):
    """Count every request and write one audit line for it, also when it is refused.

    The line holds no body, no key and no query value. ``duration_ms`` runs until the answer
    starts, so a long download or stream does not hold it back.
    """
    started = time.perf_counter()
    method = request.method
    status_code = "500"
    trace_id = current_trace_id()
    correlation_id = _request_correlation_id(request)
    request.state.correlation_id = correlation_id
    who = caller.begin(correlation_id)
    try:
        response = await call_next(request)
        status_code = str(response.status_code)
        return response
    except asyncio.CancelledError:
        status_code = "499"  # the caller went away before there was an answer
        raise
    finally:
        elapsed_ms = (time.perf_counter() - started) * 1000
        path = _route_template(request)
        gateway_metrics.REQUEST_COUNTER.labels(
            method=method, path=path, status_code=status_code
        ).inc()
        gateway_metrics.REQUEST_LATENCY.labels(method=method, path=path).observe(elapsed_ms / 1000)
        if who["actor"] is None and (key := request.headers.get("x-api-key")):
            auth.note_api_key(key)  # refused before the key was looked at
        actor = who["actor"]
        audit_log(
            "request",
            request_id=correlation_id,
            method=method,
            route=path,
            status=int(status_code),
            duration_ms=round(elapsed_ms, 2),
            actor=actor.name if actor else "unknown",
            key_id=actor.key_id if actor else "",
            role=who["role"],
            client=_client_pseudonym(request),
            trace_id=trace_id or "",
        )


async def security_hardening_headers(request: Request, call_next):
    """Inject high-integrity enterprise security headers (OWASP 2026)."""
    response = await call_next(request)

    # 2026 Enterprise baseline headers
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "0"  # Disabled in favor of strict CSP
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = (
        "accelerometer=(), camera=(), geolocation=(), gyroscope=(), magnetometer=(), microphone=(), payment=(), usb=()"
    )
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Cross-Origin-Embedder-Policy"] = "require-corp"

    # Strict Transport Security (HSTS) if not on plain HTTP dev
    if settings.ENVIRONMENT != "development":
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains; preload"
        )

    return response


def _classify_auth_failure_reason(status_code: int, detail: str) -> str:
    """Map an auth-related HTTP error to a factory_auth_failures_total reason.

    reason = invalid_key | expired_token | insufficient_role | missing_auth
    """
    text = (detail or "").lower()
    if status_code == 403 or "insufficient" in text:
        return "insufficient_role"
    if "expired" in text:
        return "expired_token"
    if "required" in text or "missing" in text:
        return "missing_auth"
    return "invalid_key"


def _route_prefix(path: str) -> str:
    """Collapse a request path to a low-cardinality route prefix label."""
    parts = [p for p in path.split("/") if p]
    if not parts:
        return "/"
    if parts[0] == "v1" and len(parts) >= 2:
        return f"/v1/{parts[1]}"
    return f"/{parts[0]}"


async def auth_failure_metrics_handler(request: Request, exc: HTTPException):
    """Record authentication/authorization failures, then delegate to the
    default HTTPException rendering so response behavior is unchanged."""
    if exc.status_code in (401, 403):
        try:
            gateway_metrics.AUTH_FAILURES_TOTAL.labels(
                reason=_classify_auth_failure_reason(exc.status_code, str(exc.detail)),
                route_prefix=_route_prefix(request.url.path),
            ).inc()
        except Exception:
            LOGGER.warning("failed to record auth failure metric", exc_info=True)
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=getattr(exc, "headers", None),
    )


async def security_and_rate_limit(request: Request, call_next):
    response: Response
    rate_limit_headers: dict[str, str] = {}
    path = request.url.path
    correlation_id = getattr(request.state, "correlation_id", "") or _request_correlation_id(
        request
    )
    is_probe = path in {"/health", "/readyz", "/metrics"}
    is_stream = path == "/v1/stream/state"

    is_safe = request.method.upper() in rate_limit.SAFE_METHODS
    active_limit = (
        settings.API_READ_RATE_LIMIT_PER_MINUTE if is_safe else settings.API_RATE_LIMIT_PER_MINUTE
    )
    if active_limit > 0 and not is_probe and not is_stream:
        redis_client = getattr(request.app.state, "redis", None)
        redis_ready = bool(getattr(request.app.state, "redis_ready", False))
        if redis_client is not None and redis_ready:
            try:
                limited, retry_after, remaining = await rate_limit.check_rate_limit(
                    redis_client,
                    rate_limit.client_identifier(request),
                    limit=active_limit,
                    bucket="read" if is_safe else "write",
                )
                if limited:
                    return JSONResponse(
                        status_code=429,
                        content={"detail": "rate limit exceeded"},
                        headers={
                            "Retry-After": str(retry_after),
                            "X-RateLimit-Limit": str(active_limit),
                            "X-RateLimit-Remaining": "0",
                            "X-Correlation-Id": correlation_id,
                        },
                    )
                rate_limit_headers = {
                    "X-RateLimit-Limit": str(active_limit),
                    "X-RateLimit-Remaining": str(remaining),
                }
            except (ConnectionError, TimeoutError, OSError, RedisConnectionError) as exc:
                # resilience: fail-open — request proceeds without rate-limit enforcement
                LOGGER.warning("rate limiter unavailable for %s: %s — failing open", path, exc)

    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    )
    if path.endswith("/content"):
        # The media route says how long the browser may keep a clip. Its errors don't.
        response.headers.setdefault("Cache-Control", "no-store")
    else:
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Correlation-Id"] = correlation_id
    trace_id = current_trace_id()
    if trace_id:
        response.headers["X-Trace-Id"] = trace_id
    for key, value in rate_limit_headers.items():
        response.headers[key] = value
    return response


async def unstorable_text_handler(_request: Request, _exc: Exception) -> JSONResponse:
    """The caller's text can't be passed on (half of a surrogate pair)."""
    return JSONResponse(status_code=400, content={"detail": UNSTORABLE_TEXT})


def install(app: FastAPI) -> None:
    """The last one added runs first."""
    app.middleware("http")(security_hardening_headers)
    app.middleware("http")(security_and_rate_limit)
    # Keep this one last: it has to see what the others refuse.
    app.middleware("http")(request_metrics_and_audit)
    app.exception_handler(HTTPException)(auth_failure_metrics_handler)
    app.exception_handler(UnicodeEncodeError)(unstorable_text_handler)

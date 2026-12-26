"""Calls to the orchestrator with the gateway's own key, and what its answers become."""

from __future__ import annotations

import functools
import logging
import re
import ssl
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import HTTPException, Response

from shared_runtime import api_errors, config, http_pool
from shared_runtime.api_error_answers import ApiProblem

from . import caller, settings
from .middleware import (
    INTERNAL_MTLS_CA_CERT,
    INTERNAL_MTLS_CLIENT_CERT,
    INTERNAL_MTLS_CLIENT_KEY,
    INTERNAL_MTLS_ENABLED,
    build_mtls_ssl_context,
)

LOGGER = logging.getLogger(__name__)
_SAFE_PATH_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def require_internal_service_api_key() -> str:
    configured_key = settings.INTERNAL_SERVICE_API_KEY.strip()
    if configured_key:
        return configured_key

    LOGGER.error(
        "INTERNAL_SERVICE_API_KEY is required for internal gateway forwarding when AUTH_MODE=%s",
        settings.AUTH_MODE,
    )
    raise ApiProblem(503, "gateway internal auth is not configured", code="gateway_not_configured")


@functools.cache
def _own_certificate() -> ssl.SSLContext | None:
    return build_mtls_ssl_context(
        ca_cert=INTERNAL_MTLS_CA_CERT,
        client_cert=INTERNAL_MTLS_CLIENT_CERT,
        client_key=INTERNAL_MTLS_CLIENT_KEY,
    )


def create_internal_client(timeout: float = 4.0, *, files: bool = False) -> httpx.AsyncClient:
    """A client for one call. ``files``: for media, so that a few players can't hold up pages."""
    verify = (INTERNAL_MTLS_ENABLED and _own_certificate()) or True
    connections = http_pool.shared("files" if files else "studio", verify=verify)
    return httpx.AsyncClient(timeout=timeout, transport=connections)


STILL_WORKING_DETAIL = (
    "This step is taking longer than the console waits. The studio is still working on it: "
    "reload the page in a few minutes before you start it again."
)


async def post_internal(
    path: str,
    *,
    json_body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    timeout: float = 4.0,
) -> Any:
    internal_key = require_internal_service_api_key()
    try:
        async with create_internal_client(timeout=timeout) as client:
            response = await client.post(
                f"{settings.ORCHESTRATOR_URL}{path}",
                json=json_body,
                params=params,
                headers={"x-api-key": internal_key, **caller.action_headers()},
            )
    except httpx.ReadTimeout as exc:
        # The step was accepted and goes on in the orchestrator.
        LOGGER.warning("orchestrator did not answer %s within %.0f s", path, timeout)
        raise ApiProblem(504, STILL_WORKING_DETAIL, code="still_working") from exc
    except httpx.RequestError as exc:
        LOGGER.warning("orchestrator internal mutation failed for %s: %s", path, exc)
        raise unreachable() from exc
    if response.status_code in {401, 403}:
        raise ApiProblem(
            502, "orchestrator internal auth rejected request", code="internal_key_rejected"
        )
    if 400 <= response.status_code < 500:
        raise refusal(response, response.status_code, "orchestrator rejected request")
    if response.status_code == 503:
        raise passed_on_503(response)
    if response.status_code >= 400:
        raise refusal(response, 502, "orchestrator internal write failed")
    caller.pass_on(response.status_code, _about_the_action(response))
    return response.json()


def unreachable() -> ApiProblem:
    return ApiProblem(502, "orchestrator unavailable", code="studio_unreachable")


def refusal(
    response: httpx.Response,
    status: int,
    otherwise: str,
    *,
    detail: str | None = None,
) -> ApiProblem:
    """The orchestrator's error as the gateway's own answer.

    Its code and next step go on when they fit ``status``. ``detail`` replaces its reason, and
    ``otherwise`` is said when it gave none.
    """
    try:
        payload = response.json()
    except ValueError:
        LOGGER.warning("orchestrator answered %s without json", response.status_code)
        payload = {}
    payload = payload if isinstance(payload, dict) else {}
    said = api_errors.passed_on(payload, status)
    # A failure nobody foresaw has nothing to say that a caller can use.
    unforeseen = api_errors.is_unforeseen(payload)
    return ApiProblem(
        status,
        detail or (None if unforeseen else payload.get("detail")) or otherwise,
        code=said.get("code") or api_errors.code_for_status(status),
        message=said.get("message"),
        next_step=said.get("next_step"),
        headers=_about_the_action(response) or None,
    )


def _about_the_action(response: httpx.Response) -> dict[str, str]:
    """When to try again, and whether this is the first answer to the same request."""
    given = getattr(response, "headers", None) or {}
    return {
        name: str(given[name.lower()])
        for name in ("Retry-After", "Idempotency-Replayed")
        if name.lower() in given
    }


def passed_on_503(response: httpx.Response) -> HTTPException:
    """The orchestrator cannot serve this right now: its reason, and when to try again."""
    return refusal(response, 503, "orchestrator unavailable")


def validate_path_identifier(value: str, label: str = "identifier") -> str:
    """Reject path traversal, slashes, or query/fragment characters in proxy path params."""
    candidate = str(value or "")
    if (
        not candidate
        or candidate.startswith(".")
        or ".." in candidate
        or not _SAFE_PATH_IDENTIFIER_RE.fullmatch(candidate)
    ):
        raise HTTPException(status_code=400, detail=f"Invalid {label}")
    return candidate


def _is_internal_object_store_url(location: str) -> bool:
    """Return True when a redirect target points at the internal object store."""
    parsed = urlparse(location)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    target_host = parsed.hostname.lower()
    target_port = parsed.port or (443 if parsed.scheme == "https" else 80)

    configured = config.text("OBJECT_STORAGE_ENDPOINT", default="")
    if configured:
        cfg_parsed = urlparse(configured)
        cfg_host = (cfg_parsed.hostname or "").lower()
        cfg_port = cfg_parsed.port or (443 if cfg_parsed.scheme == "https" else 80)
        if cfg_host and target_host == cfg_host and target_port == cfg_port:
            return True

    return target_host == "object-store" and target_port == 9000


async def get_internal(path: str, *, params: dict[str, Any] | None = None) -> Any:
    internal_key = require_internal_service_api_key()
    proxy_timeout = config.number("GATEWAY_INTERNAL_TIMEOUT_SECONDS")
    try:
        async with create_internal_client(timeout=proxy_timeout) as client:
            response = await client.get(
                f"{settings.ORCHESTRATOR_URL}{path}",
                params=params,
                headers={"x-api-key": internal_key, **caller.headers()},
            )
    except httpx.RequestError as exc:
        LOGGER.warning("orchestrator internal query failed for %s: %s", path, exc)
        raise unreachable() from exc
    if response.status_code == 404:
        raise refusal(response, 404, "", detail="resource not found")
    if response.status_code in {401, 403}:
        raise ApiProblem(
            502, "orchestrator internal auth rejected request", code="internal_key_rejected"
        )
    if 400 <= response.status_code < 500:
        raise refusal(response, response.status_code, "orchestrator rejected request")
    if response.status_code == 503:
        raise passed_on_503(response)
    if response.status_code >= 500:
        raise ApiProblem(502, "orchestrator internal query failed", code="service_failed")
    resp_headers = getattr(response, "headers", None) or {}
    if 300 <= response.status_code < 400:
        location = str(resp_headers.get("location") or "").strip()
        if location and _is_internal_object_store_url(location):
            try:
                async with create_internal_client(timeout=proxy_timeout) as client:
                    obj_resp = await client.get(location, follow_redirects=False)
            except httpx.RequestError as exc:
                LOGGER.warning("object store redirect fetch failed for %s: %s", path, exc)
                raise ApiProblem(502, "object store unavailable", code="service_failed") from exc
            obj_headers = getattr(obj_resp, "headers", None) or {}
            forward_headers: dict[str, str] = {}
            if "content-disposition" in obj_headers:
                forward_headers["Content-Disposition"] = str(obj_headers["content-disposition"])
            return Response(
                content=getattr(obj_resp, "content", b""),
                status_code=obj_resp.status_code,
                media_type=obj_headers.get("content-type") or "application/octet-stream",
                headers=forward_headers,
            )
        redirect_headers = {"Location": location} if location else {}
        return Response(status_code=response.status_code, headers=redirect_headers)
    content_type = str(resp_headers.get("content-type") or "").lower()
    if content_type and "application/json" not in content_type and hasattr(response, "content"):
        forward_headers = {}
        if "content-disposition" in resp_headers:
            forward_headers["Content-Disposition"] = str(resp_headers["content-disposition"])
        return Response(
            content=response.content,
            status_code=response.status_code,
            media_type=resp_headers.get("content-type"),
            headers=forward_headers,
        )
    if hasattr(response, "content") and not response.content:
        return Response(status_code=response.status_code)
    return response.json()

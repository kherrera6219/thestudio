"""Files from the orchestrator, passed on to the browser as they arrive."""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
from fastapi import HTTPException

from shared_runtime import config

from . import caller, proxy, settings


async def stream(
    path: str, headers: dict[str, str] | None = None, *, missing: str, failed: str
) -> tuple[httpx.Response, AsyncIterator[bytes]]:
    """Ask the orchestrator for a file. It is passed on as it arrives, never held in memory.

    ``missing`` and ``failed`` are what the caller reads when there is none.
    """
    asked = {
        "x-api-key": proxy.require_internal_service_api_key(),
        **caller.headers(),
        **(headers or {}),
    }
    timeout = config.number("GATEWAY_MEDIA_TIMEOUT_SECONDS")
    client = proxy.create_internal_client(timeout=timeout, files=True)
    try:
        upstream = await client.send(
            client.build_request("GET", f"{settings.ORCHESTRATOR_URL}{path}", headers=asked),
            stream=True,
        )
    except httpx.RequestError as exc:
        await client.aclose()
        raise proxy.unreachable() from exc

    status = upstream.status_code
    if status >= 400 and status != 416:
        try:
            if status in (404, 409, 410, 503):
                await upstream.aread()
        finally:
            await upstream.aclose()
            await client.aclose()
        if status == 503:
            raise proxy.passed_on_503(upstream)
        if status == 404:
            raise proxy.refusal(upstream, 404, missing, detail=missing)
        if status in (409, 410):
            raise proxy.refusal(upstream, status, failed)
        raise HTTPException(status_code=502, detail=failed)

    async def body() -> AsyncIterator[bytes]:
        try:
            async for chunk in upstream.aiter_bytes():
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    return upstream, body()

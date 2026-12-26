"""Requests per minute for each caller, counted in Redis."""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import Any

from fastapi import Request

from . import settings

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def client_identifier(request: Request) -> str:
    api_key = request.headers.get("x-api-key")
    if api_key:
        # HMAC-SHA256 is intentional here: this is a rate-limit bucket key, not password storage.
        # Fast, deterministic, keyed hashing is required — bcrypt/argon2 would break rate limiting
        # (non-deterministic salts) and add unacceptable per-request latency.
        digest = hmac.digest(settings.RATE_LIMIT_HMAC_KEY, api_key.encode("utf-8"), "sha256").hex()
        return f"api-key:{digest}"

    return f"ip:{client_address(request)}"


def client_address(request: Request) -> str:
    """The caller's address; a proxy's word for it only when that proxy is trusted."""
    forwarded_for = (
        request.headers.get("x-forwarded-for", "") if settings.GATEWAY_TRUST_PROXY_HEADERS else ""
    )
    if forwarded_for:
        return forwarded_for.split(",")[0].strip()
    return request.client.host if request.client is not None else "unknown"


async def check_rate_limit(
    redis_client: Any,
    identifier: str,
    *,
    limit: int | None = None,
    bucket: str = "all",
) -> tuple[bool, int, int]:
    """Count one request against *bucket* for *identifier*.

    Read and write traffic use separate buckets so they cannot starve each
    other. Mission Control polls ~13 read requests per cycle on the same
    credential the rest of the system uses, which exhausted a single shared
    120/min budget and made creating a production return 429 -- an open browser tab
    denied service to every other client, including the live test suite.
    """
    # Resolved here, not as a default argument: a default binds at definition
    # time, so a reconfigured or monkeypatched module constant would be ignored.
    effective_limit = settings.API_RATE_LIMIT_PER_MINUTE if limit is None else limit
    window = int(time.time() // settings.RATE_LIMIT_WINDOW_SECONDS)
    identifier_hash = hashlib.sha256(identifier.encode("utf-8")).hexdigest()
    key = f"{settings.RATE_LIMIT_KEY_PREFIX}:{bucket}:{identifier_hash}:{window}"
    ttl = settings.RATE_LIMIT_WINDOW_SECONDS + 5
    pipeline_fn = getattr(redis_client, "pipeline", None)
    if callable(pipeline_fn):
        async with pipeline_fn(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, ttl, nx=True)
            results = await pipe.execute()
        current = int(results[0])
    else:
        current = int(await redis_client.incr(key))
        if current == 1:
            await redis_client.expire(key, ttl)

    retry_after = settings.RATE_LIMIT_WINDOW_SECONDS - int(
        time.time() % settings.RATE_LIMIT_WINDOW_SECONDS
    )
    remaining = max(0, effective_limit - current)
    return current > effective_limit, retry_after, remaining

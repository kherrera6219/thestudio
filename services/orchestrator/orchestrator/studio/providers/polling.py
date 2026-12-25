"""Asking about a job that is already paid for.

One dropped connection must not lose a clip the provider has accepted or finished: the
studio would film, and pay for, the shot again.
"""

from __future__ import annotations

import asyncio
from typing import Any, Final

import httpx

MAX_TRIES: Final[int] = 5


async def patient_get(
    client: httpx.AsyncClient, url: str, *, pause_s: float, **kwargs: Any
) -> httpx.Response:
    """GET ``url``, trying again after network errors, 429 and 5xx with growing pauses.

    Returns the last answer, or raises the last network error.
    """
    for attempt in range(1, MAX_TRIES + 1):
        try:
            response = await client.get(url, **kwargs)
        except httpx.TransportError:
            if attempt == MAX_TRIES:
                raise
        else:
            passing = response.status_code == 429 or response.status_code >= 500
            if not passing or attempt == MAX_TRIES:
                return response
        await asyncio.sleep(pause_s * attempt)
    raise AssertionError("unreachable")

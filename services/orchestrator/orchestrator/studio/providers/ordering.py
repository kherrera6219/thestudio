"""Sending a paid order, and what a failed one means for the bill."""

from __future__ import annotations

from typing import Any, Final

import httpx

from ...http_outcomes import NEVER_SENT
from ..media_providers import ProviderCharged, ProviderError, ProviderNotCharged, order_sending

# 4xx answers that do not say the order was turned down: the provider or a proxy on the
# way gave up waiting, and the work may have been done.
_UNCLEAR_4XX: Final[frozenset[int]] = frozenset({408, 499})


async def send_order(
    client: httpx.AsyncClient, url: str, *, provider: str, label: str, price: float, **kwargs: Any
) -> httpx.Response:
    """POST one billable order. The spend record says it was sent before it goes out."""
    await order_sending(provider)
    try:
        return await client.post(url, **kwargs)
    except NEVER_SENT as exc:
        raise ProviderNotCharged(f"{label} request failed: {exc}") from exc
    except httpx.HTTPError as exc:
        # The request was sent, so the provider may finish the job and bill it.
        raise ProviderCharged(
            f"{label} did not answer: {type(exc).__name__}", cost_usd=price
        ) from exc


def error_for(status: int, message: str) -> ProviderError:
    """The error for a failed answer: a 4xx turned the order down, a 5xx leaves it open."""
    if 400 <= status < 500 and status not in _UNCLEAR_4XX:
        return ProviderNotCharged(message)
    return ProviderError(message)

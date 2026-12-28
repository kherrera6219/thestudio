"""Sending a paid order, and what a failed one means for the bill."""

from __future__ import annotations

from typing import Any, Final

import httpx

from ...http_outcomes import NEVER_SENT, asked_wait_seconds
from ..media_providers import (
    ProviderCharged,
    ProviderError,
    ProviderNotCharged,
    ProviderRejected,
    order_sending,
)

# 4xx answers that do not say the order was turned down: the provider or a proxy on the
# way gave up waiting, and the work may have been done.
_UNCLEAR_4XX: Final[frozenset[int]] = frozenset({408, 499})
# Answers about the order itself, the key or the account: the next try gets the same one.
_FAILS_AGAIN: Final[frozenset[int]] = frozenset({400, 401, 402, 403, 404, 422})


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


def error_for(response: httpx.Response, message: str) -> ProviderError:
    """The error for a failed answer: a 4xx turned the order down, a 5xx leaves it open."""
    status, wait = response.status_code, asked_wait_seconds(response)
    if status in _FAILS_AGAIN:
        return ProviderRejected(message)
    if 400 <= status < 500 and status not in _UNCLEAR_4XX:
        return ProviderNotCharged(message, retry_after_s=wait)
    return ProviderError(message, retry_after_s=wait)

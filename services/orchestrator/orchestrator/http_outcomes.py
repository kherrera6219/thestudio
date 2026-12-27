"""http_outcomes.py: what a provider's failed answer means: was it sent, and when to try again."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Final

import httpx

# Raised before the request goes out, so the provider cannot have billed it. After any
# other error (a read timeout, a dropped connection) it may have done the work.
NEVER_SENT: Final[tuple[type[Exception], ...]] = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.PoolTimeout,
    httpx.ProxyError,
    httpx.UnsupportedProtocol,
    httpx.LocalProtocolError,
    httpx.InvalidURL,
)


def _seconds(value: Any) -> float | None:
    try:
        seconds = float(value)
    except TypeError, ValueError:
        return None
    return max(0.0, seconds) if math.isfinite(seconds) else None


def _until(date: str, now: datetime | None) -> float | None:
    """The seconds until an HTTP date, 0 when it has passed."""
    try:
        then = parsedate_to_datetime(date)
    except TypeError, ValueError:
        return None
    if then.tzinfo is None:
        then = then.replace(tzinfo=UTC)
    return max(0.0, (then - (now or datetime.now(UTC))).total_seconds())


def _google_retry_info(response: httpx.Response) -> float | None:
    """Google names the wait in the body (``google.rpc.RetryInfo``), not in a header."""
    try:
        details = response.json()["error"]["details"]
        delays = [item["retryDelay"] for item in details if "retryDelay" in item]
        return _seconds(str(delays[0]).removesuffix("s"))
    except ValueError, KeyError, IndexError, TypeError:
        return None


def asked_wait_seconds(response: httpx.Response, *, now: datetime | None = None) -> float | None:
    """How long the provider asks us to wait before we try again. None: it does not say."""
    if header := (response.headers.get("Retry-After") or "").strip():
        seconds = _seconds(header)
        return _until(header, now) if seconds is None else seconds
    return _google_retry_info(response) if response.status_code in {429, 503} else None

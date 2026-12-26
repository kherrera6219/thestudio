"""http_outcomes.py: which failed requests certainly never reached the provider."""

from __future__ import annotations

from typing import Final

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

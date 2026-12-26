"""The Health page's answer: what the orchestrator found, this service, and the errors of both."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime
from typing import Any, Final

from fastapi import HTTPException

from shared_runtime import health_items, recent_errors
from shared_runtime.version import VERSION

from . import proxy

LOGGER = logging.getLogger(__name__)

# The orchestrator gives each of its checks three seconds.
ANSWER_S: Final[float] = 8.0
# Only the orchestrator can look at these.
_BLIND: Final[tuple[tuple[str, str, str], ...]] = (
    ("disk", "disk", "The free disk space"),
    ("backup", "backups", "The backups"),
    ("restore_test", "backups", "The restore test"),
    ("jobs", "jobs", "The work in progress"),
    ("spend", "spending", "The spending"),
)


async def snapshot() -> dict[str, Any]:
    try:
        studio = await asyncio.wait_for(proxy.get_internal("/internal/operations/health"), ANSWER_S)
    except (HTTPException, TimeoutError) as exc:
        LOGGER.warning("the studio's health was not answered: %s", type(exc).__name__)
        studio = _without_studio()
    items = list(studio["items"])
    items.insert(
        1,
        health_items.service(
            "api-gateway", True, version=VERSION, expected=str(studio.get("version") or "")
        ),
    )
    found = [(float(at), str(number)) for at, number in studio.get("errors") or []]
    now = time.time()
    items.append(health_items.errors([*found, *recent_errors.entries(now)], now))
    return {"checked_at": studio["checked_at"], "items": items}


def _without_studio() -> dict[str, Any]:
    why = "The studio service does not answer, and only it can tell."
    away = health_items.service(
        "orchestrator", False, detail="Nothing can be made or changed until it is back."
    )
    blind = [
        health_items.item(name, area, "unknown", f"{what} can't be checked right now", why)
        for name, area, what in _BLIND
    ]
    others = [
        health_items.service(name, None, detail=why)
        for name in ("postgres", "redis", "object-store", "render-worker", "protocol-bus-mcp")
    ]
    return {"checked_at": datetime.now(UTC).isoformat(), "items": [away, *others, *blind]}

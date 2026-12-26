"""How many errors a service had lately, and their reference numbers. Never what they said.

Kept in memory for the Health page: a service that restarts begins again. What was wrong is
in the log, under the number.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any, Final

from . import reference

DAY_S: Final[float] = 24 * 3600.0
HOUR_S: Final[float] = 3600.0
SHOWN: Final[int] = 5
_lock = threading.Lock()
_seen: deque[tuple[float, str]] = deque(maxlen=1000)


def note(request_id: str = "", *, at: float | None = None) -> None:
    """Count one error. Several of one request count once."""
    found = request_id or reference.current.get()
    with _lock:
        if not found or all(known != found for _, known in _seen):
            _seen.append((time.time() if at is None else at, found))


def clear() -> None:
    """Forget everything (tests)."""
    with _lock:
        _seen.clear()


def entries(now: float | None = None) -> list[tuple[float, str]]:
    """When each error of the past day was, and its number, oldest first."""
    now = time.time() if now is None else now
    with _lock:
        return [(at, found) for at, found in _seen if now - at <= DAY_S]


def summary(found: Iterable[tuple[float, str]], now: float) -> dict[str, Any]:
    """The errors of one or more services: how many, and the newest numbers first."""
    newest: dict[str, float] = {}
    for index, (at, number) in enumerate(found):
        key = number or f"#{index}"  # without a number, each is one of its own
        newest[key] = max(at, newest.get(key, 0.0))
    day = {key: at for key, at in newest.items() if now - at <= DAY_S}
    last = max(day.values(), default=None)
    return {
        "hour": sum(now - at <= HOUR_S for at in day.values()),
        "day": len(day),
        "last_at": datetime.fromtimestamp(last, UTC).isoformat() if last is not None else None,
        "references": [
            key for key in sorted(day, key=lambda key: -day[key]) if not key.startswith("#")
        ][:SHOWN],
    }


class _Counter(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        """Take the time and the number, and leave the text."""
        note(str(getattr(record, "request_id", "") or ""), at=record.created)


HANDLER: Final[logging.Handler] = _Counter(level=logging.ERROR)

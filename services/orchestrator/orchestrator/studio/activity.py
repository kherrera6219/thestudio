"""Who is really working right now.

The Agents page used to guess from a production's status, so roles that did nothing
showed as busy. Roles now report themselves: every model call and every production step
runs inside ``working``, and the heartbeat loop reads ``snapshot``. All studio work runs
in the orchestrator process, so an in-memory record is enough; it is empty after a
restart, like the work itself.
"""

from __future__ import annotations

import functools
import threading
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Final

# A finished step still counts for this long, so short model calls are not missed
# between two heartbeats.
LINGER_S: Final[float] = 12.0

current_production: ContextVar[str] = ContextVar("studio_current_production", default="")
# Work for the studio itself, such as the benchmark: paid for, but by no production.
current_studio_work: ContextVar[bool] = ContextVar("studio_current_studio_work", default=False)

_lock = threading.Lock()
_running: dict[tuple[str, str], int] = {}
_finished: dict[tuple[str, str], float] = {}


@contextmanager
def for_production(production_id: str) -> Iterator[None]:
    """Attribute the work inside to ``production_id``."""
    token = current_production.set(str(production_id or ""))
    try:
        yield
    finally:
        current_production.reset(token)


@contextmanager
def studio_work() -> Iterator[None]:
    """Count the paid calls inside toward the monthly cap although no production owns them."""
    token = current_studio_work.set(True)
    try:
        yield
    finally:
        current_studio_work.reset(token)


@contextmanager
def working(*short_codes: str) -> Iterator[None]:
    """Mark roles as working on the current production; no production, no record."""
    production_id = current_production.get()
    keys = [(code, production_id) for code in short_codes if code and production_id]
    with _lock:
        for key in keys:
            _running[key] = _running.get(key, 0) + 1
    try:
        yield
    finally:
        now = time.monotonic()
        with _lock:
            for key in keys:
                left = _running.get(key, 1) - 1
                if left > 0:
                    _running[key] = left
                else:
                    _running.pop(key, None)
                _finished[key] = now


def snapshot(*, linger_s: float = LINGER_S) -> dict[str, set[str]]:
    """Role short code -> the productions it is working on, or just finished a step of."""
    now = time.monotonic()
    found: dict[str, set[str]] = {}
    with _lock:
        for key, ended in list(_finished.items()):
            if now - ended > linger_s:
                del _finished[key]
        for code, production_id in [*_running, *_finished]:
            found.setdefault(code, set()).add(production_id)
    return found


def reset() -> None:
    """Forget everything (tests)."""
    with _lock:
        _running.clear()
        _finished.clear()


def step[**P, T](
    *short_codes: str,
) -> Callable[[Callable[P, Awaitable[T]]], Callable[P, Awaitable[T]]]:
    """Decorate a production step ``(settings, production_id, ...)`` with who does it."""

    def wrap(func: Callable[P, Awaitable[T]]) -> Callable[P, Awaitable[T]]:
        @functools.wraps(func)
        async def inner(*args: P.args, **kwargs: P.kwargs) -> T:
            production_id: Any = args[1] if len(args) > 1 else kwargs.get("production_id", "")
            with for_production(str(production_id)), working(*short_codes):
                return await func(*args, **kwargs)

        return inner

    return wrap

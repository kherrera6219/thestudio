"""Who is really working right now.

The Agents page used to guess from a production's status, so roles that did nothing
showed as busy. Roles now report themselves: every model call and every production step
runs inside ``working``, and the heartbeat loop reads ``snapshot``. This record is of one
process; ``job_keeper`` copies it to the job's row, where other processes and a later start
find it.
"""

from __future__ import annotations

import functools
import threading
import time
from collections import deque
from collections.abc import Awaitable, Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

# A finished step still counts for this long, so short model calls are not missed
# between two heartbeats.
LINGER_S: Final[float] = 12.0

current_production: ContextVar[str] = ContextVar("studio_current_production", default="")
# Work for the studio itself, such as the benchmark: paid for, but by no production.
current_studio_work: ContextVar[bool] = ContextVar("studio_current_studio_work", default=False)

# The shot that is worked on, for the words about it.
current_shot: ContextVar[str] = ContextVar("studio_current_shot", default="")

_lock = threading.Lock()
_running: dict[tuple[str, str], int] = {}
_finished: dict[tuple[str, str], float] = {}
# Production -> the steps it is in, outermost first, in words for a person.
_steps: dict[str, list[str]] = {}


@dataclass(slots=True)
class Work:
    """One piece of work of one or more roles, for the page that shows it as it happens."""

    short_codes: tuple[str, ...]
    doing: str
    started_at: str
    # How long it usually takes, when that is known.
    usual_s: float | None = None
    finished_at: str | None = None


# Production -> its newest pieces of work, oldest first. Of the productions, the newest.
WORK_KEPT: Final[int] = 60
_PRODUCTIONS_KEPT: Final[int] = 50
_work: dict[str, deque[Work]] = {}


@contextmanager
def for_production(production_id: str) -> Iterator[None]:
    """Attribute the work inside to ``production_id``."""
    token = current_production.set(str(production_id or ""))
    try:
        yield
    finally:
        current_production.reset(token)


@contextmanager
def for_shot(shot_id: str) -> Iterator[None]:
    """Name ``shot_id`` in what is said about the work inside."""
    token = current_shot.set(shot_id)
    try:
        yield
    finally:
        current_shot.reset(token)


def named(words: str) -> str:
    """The words with the shot's name in place of "a shot"."""
    shot_id = current_shot.get()
    return words.replace("a shot", f"shot {shot_id}") if shot_id else words


@contextmanager
def studio_work() -> Iterator[None]:
    """Count the paid calls inside toward the monthly cap although no production owns them."""
    token = current_studio_work.set(True)
    try:
        yield
    finally:
        current_studio_work.reset(token)


@contextmanager
def working(*short_codes: str, doing: str = "", usual_s: float | None = None) -> Iterator[None]:
    """Mark roles as working on the current production; no production, no record.

    ``doing`` is what they do when it is less than the whole step, such as one shot.
    """
    production_id = current_production.get()
    keys = [(code, production_id) for code in short_codes if code and production_id]
    with _lock:
        for key in keys:
            _running[key] = _running.get(key, 0) + 1
        codes = tuple(code for code, _ in keys)
        work = _begin(production_id, codes, doing, usual_s) if keys else None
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
            if work is not None:
                work.finished_at = datetime.now(UTC).isoformat()


def _begin(
    production_id: str, short_codes: tuple[str, ...], doing: str, usual_s: float | None
) -> Work:
    """Note a piece of work. The caller holds the lock."""
    steps = _steps.get(production_id)
    words = doing or (steps[-1] if steps else "")
    work = Work(short_codes, words, datetime.now(UTC).isoformat(), usual_s)
    kept = _work.pop(production_id, None) or deque(maxlen=WORK_KEPT)
    kept.append(work)
    _work[production_id] = kept  # now the newest production
    while len(_work) > _PRODUCTIONS_KEPT:
        del _work[next(iter(_work))]
    return work


def work_since(production_id: str, since: datetime, limit: int) -> list[Work]:
    """What was done for a production from ``since`` on: all that runs, and the newest rest."""
    with _lock:
        found = [
            work
            for work in _work.get(production_id, ())
            if datetime.fromisoformat(work.started_at) >= since
        ]
    ended = [work for work in found if work.finished_at]
    dropped = {id(work) for work in ended[: max(0, len(found) - limit)]}
    return [work for work in found if id(work) not in dropped]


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


def doing(production_id: str) -> str:
    """The step a production is in, such as ``filming the shots``, or ``""``."""
    with _lock:
        steps = _steps.get(production_id)
        return steps[-1] if steps else ""


@contextmanager
def _in_step(production_id: str, words: str) -> Iterator[None]:
    if not words:
        yield
        return
    with _lock:
        _steps.setdefault(production_id, []).append(words)
    try:
        yield
    finally:
        with _lock:
            steps = _steps.get(production_id, [])
            if words in steps:
                steps.remove(words)
            if not steps:
                _steps.pop(production_id, None)


def saying(words: str) -> AbstractContextManager[None]:
    """What the current production's job does inside, in words that fit after "while"."""
    production_id = current_production.get()
    return _in_step(production_id, words if production_id else "")


def reset() -> None:
    """Forget everything (tests)."""
    with _lock:
        _steps.clear()
        _work.clear()
        _running.clear()
        _finished.clear()


def step[**P, T](
    *short_codes: str,
    doing: str = "",
    usual_s: float | None = None,
) -> Callable[[Callable[P, Awaitable[T]]], Callable[P, Awaitable[T]]]:
    """Decorate a production step ``(settings, production_id, ...)`` with who does it.

    ``doing`` says it in words that fit after "while", for a run that is interrupted.
    """

    def wrap(func: Callable[P, Awaitable[T]]) -> Callable[P, Awaitable[T]]:
        @functools.wraps(func)
        async def inner(*args: P.args, **kwargs: P.kwargs) -> T:
            production_id: Any = args[1] if len(args) > 1 else kwargs.get("production_id", "")
            with (
                for_production(str(production_id)),
                _in_step(str(production_id), doing),
                working(*short_codes, usual_s=usual_s),
            ):
                return await func(*args, **kwargs)

        return inner

    return wrap

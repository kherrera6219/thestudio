"""job_stop.py: how a person's Stop reaches the running work.

Stop starts nothing new. An order that was already sent is waited for and kept, because it
is paid for; then the run ends as ``stopped``. "Stop now" cancels the waiting too
(``job_keeper``).

``StopRequested`` is raised where paid work begins: ``storage_spend`` refuses the
reservation, and ``mark_submitted`` refuses an order that was reserved but not yet sent. It
is not an ``Exception``, like ``CancelledError``, so no handler for failures can take a stop
for a failed shot or a failed review. Work that costs nothing looks for itself: call
``check()`` between steps, and do long free work (a render) inside ``unless_stopped``.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
from collections.abc import Awaitable, Coroutine
from contextvars import ContextVar
from typing import Any, Final

STOPPED: Final[str] = "it was stopped"


class StopRequested(BaseException):
    """A person asked this job to stop, so it starts nothing new."""

    def __init__(self) -> None:
        super().__init__(STOPPED)


class StopSignal:
    """Whether one job was asked to stop. Threads and other event loops may ask and wait."""

    def __init__(self) -> None:
        self.asked = False
        # The person does not want to wait for sent orders either.
        self.now = False
        self._lock = threading.Lock()
        self._waiting: set[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = set()

    def ask(self) -> None:
        with self._lock:
            self.asked = True
            waiting = list(self._waiting)
        for loop, event in waiting:
            with contextlib.suppress(RuntimeError):  # that loop is closed
                loop.call_soon_threadsafe(event.set)

    async def wait(self) -> None:
        """Until somebody asks."""
        waiter = (asyncio.get_running_loop(), asyncio.Event())
        with self._lock:
            if self.asked:
                return
            self._waiting.add(waiter)
        try:
            await waiter[1].wait()
        finally:
            with self._lock:
                self._waiting.discard(waiter)


# Set for everything a claimed job does, threads included, next to ``job_fence.current_job``.
current_stop: ContextVar[StopSignal | None] = ContextVar("studio_current_stop", default=None)


def asked() -> bool:
    """Whether the current job was asked to stop."""
    signal = current_stop.get()
    return signal is not None and signal.asked


def check() -> None:
    """Between two steps: raise ``StopRequested`` if the current job was asked to stop."""
    if asked():
        raise StopRequested


def refuse() -> StopRequested:
    """The database says that a stop was asked for: tell the rest of the job too."""
    if (signal := current_stop.get()) is not None:
        signal.ask()
    return StopRequested()


async def pause(seconds: float) -> None:
    """Wait before trying again, but not once the job was asked to stop."""
    signal = current_stop.get()
    if signal is None:
        await asyncio.sleep(seconds)
        return
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(signal.wait(), timeout=seconds)
    check()


async def unless_stopped[T](work: Coroutine[Any, Any, T]) -> T:
    """Do work that costs nothing; a stop cancels it, waits for its end and raises."""
    signal = current_stop.get()
    if signal is None:
        return await work
    doing = asyncio.create_task(work)
    stop = asyncio.create_task(signal.wait())
    try:
        await asyncio.wait({doing, stop}, return_when=asyncio.FIRST_COMPLETED)
        if not doing.done():
            raise StopRequested
        return doing.result()
    finally:
        stop.cancel()
        if not doing.done():
            doing.cancel()
            await asyncio.wait({doing})


async def all_done[T](*jobs: Awaitable[T]) -> list[T]:
    """Like ``asyncio.gather``, but when one ends badly the others are still waited for.

    A sibling may have an order out at a provider: that work is paid for, so it is kept.
    """
    results = await asyncio.gather(*jobs, return_exceptions=True)
    problems = [r for r in results if isinstance(r, BaseException)]
    if problems:
        raise next((p for p in problems if isinstance(p, StopRequested)), problems[0])
    return [r for r in results if not isinstance(r, BaseException)]

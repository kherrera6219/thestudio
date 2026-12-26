"""spend_settling.py: spend records are written even while their task is being cancelled.

A cancelled task (a restart, a closed request) must still close its reservation, or money
that was spent goes missing from the caps.
"""

from __future__ import annotations

import asyncio
import contextvars
import functools
import logging
from collections.abc import Callable
from typing import Any

from . import storage_jobs, storage_spend
from .job_fence import JobLost, current_job

LOGGER = logging.getLogger(__name__)


async def finish[T](func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run a blocking call in a thread and wait for its end, whatever happens.

    When the task is cancelled meanwhile, ``CancelledError`` is raised after the call has
    ended, not before.
    """
    call = functools.partial(contextvars.copy_context().run, func, *args, **kwargs)
    # A plain executor future, not a task: shutting down the loop cancels every task.
    future = asyncio.get_running_loop().run_in_executor(None, call)
    cancelled: asyncio.CancelledError | None = None
    while not future.done():
        try:
            await asyncio.wait({future})
        except asyncio.CancelledError as exc:
            cancelled = exc
    if cancelled is not None:
        if not future.cancelled() and (error := future.exception()) is not None:
            LOGGER.warning("a spend record failed during a cancellation", exc_info=error)
        raise cancelled
    return future.result()


async def hold(settings: Any, reserve: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """Make a reservation; one made just as the task is cancelled is released again.

    A job whose lease ran out (the PC was asleep, the database was away) is renewed first,
    if nobody has closed it. Otherwise ``JobLost``: this process may not spend any more.
    """
    held: list[dict[str, Any]] = []

    async def make() -> None:
        await finish(lambda: held.append(reserve()))

    try:
        try:
            await make()
        except JobLost:
            job = current_job.get()
            if job is None or await finish(storage_jobs.renew, settings, job) is None:
                raise
            await make()
    except asyncio.CancelledError:
        for reservation in held:
            await finish(storage_spend.release, settings, reservation["reservation_id"])
        raise
    return held[0]

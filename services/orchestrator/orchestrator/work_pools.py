"""work_pools.py: separate threads for quick database work, media files and maintenance.

One pool for everything let a backup, or a few large downloads, take every thread while
heartbeats and spend records waited. ``asyncio.to_thread`` uses the database pool (the
loop's default); work that moves files or runs for minutes says so by calling ``media``,
``maintenance`` or ``upkeep``.
"""

from __future__ import annotations

import asyncio
import contextvars
import functools
import os
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Final

DATABASE_THREADS: Final[int] = 20
MEDIA_THREADS: Final[int] = 8
# A backup or a restore holds one for minutes; the other lists and checks backups meanwhile.
MAINTENANCE_THREADS: Final[int] = 2

_MEDIA: Final = ThreadPoolExecutor(MEDIA_THREADS, thread_name_prefix="studio-media")
_MAINTENANCE: Final = ThreadPoolExecutor(
    MAINTENANCE_THREADS, thread_name_prefix="studio-maintenance"
)


def _step_aside() -> None:
    """On Linux each thread has its own priority: let everything else go first."""
    if hasattr(os, "setpriority"):
        os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)


_UPKEEP: Final = ThreadPoolExecutor(1, thread_name_prefix="studio-upkeep", initializer=_step_aside)


def install(loop: asyncio.AbstractEventLoop) -> None:
    """Make the database pool the loop's default."""
    loop.set_default_executor(
        ThreadPoolExecutor(DATABASE_THREADS, thread_name_prefix="studio-database")
    )


async def _run[T](pool: ThreadPoolExecutor, func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Like ``asyncio.to_thread``, in ``pool``: context variables come along."""
    call = functools.partial(contextvars.copy_context().run, func, *args, **kwargs)
    return await asyncio.get_running_loop().run_in_executor(pool, call)


async def media[T](func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run work that reads or writes media files."""
    return await _run(_MEDIA, func, *args, **kwargs)


async def maintenance[T](func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run a backup, a restore, or work on the backup folder."""
    return await _run(_MAINTENANCE, func, *args, **kwargs)


async def upkeep[T](func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run scheduled upkeep: one piece at a time, at a low priority."""
    return await _run(_UPKEEP, func, *args, **kwargs)

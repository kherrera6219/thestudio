"""studio_maintenance.py: the studio looks after itself.

A backup every day, a test restore every week, and removing what is no longer kept. There is
no clock to miss: a task is due when enough time has passed since its last run, and the
database holds when that was. So a day on which the PC was off is made up once after the next
start, and never twice. Each run is a job (``storage_jobs``): with several orchestrators on
one database exactly one does it, and it never meets a restore.

It stays out of the way. It waits a few minutes after a start, begins nothing while a film is
being worked on, and copies at a low priority. What fails shows in Settings and is tried
again, with longer and longer pauses.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import threading
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Final

from shared_runtime import config, reference

from . import (
    backup_files,
    idempotency,
    job_keeper,
    storage_agents,
    storage_job_views,
    storage_jobs,
    storage_upkeep,
    studio_backup,
    studio_deletion,
    studio_restore_test,
    studio_storage,
    work_pools,
)
from .studio import storage_policy

LOGGER = logging.getLogger(__name__)

# Two hours less than a day: on a PC that is always on, the newest backup is never a day old.
DAILY: Final[timedelta] = timedelta(hours=22)
WEEKLY: Final[timedelta] = timedelta(days=7)
_LOOK_S: Final[float] = 30.0


@dataclass(frozen=True)
class Task:
    """One piece of upkeep. ``kind`` is its job's; ``wanted`` says whether it applies at all."""

    name: str
    every: timedelta
    kind: str
    work: Callable[[Any], Awaitable[dict[str, Any]]]
    wanted: Callable[[Any], bool] = lambda _settings: True


async def _backup(app: Any) -> dict[str, Any]:
    settings = app.state.settings
    return await work_pools.upkeep(lambda: studio_backup.create_backup(settings, scheduled=True))


async def _restore_test(app: Any) -> dict[str, Any]:
    return await work_pools.upkeep(studio_restore_test.run, app.state.settings)


async def _empty_trash(app: Any) -> dict[str, Any]:
    """Step by step until nothing is left that can go now."""
    done = {"productions": 0, "files": 0}
    while True:
        step = await work_pools.upkeep(studio_deletion.purge_expired, app.state.settings)
        for name in done:
            done[name] += step[name]
        if step["failed"]:
            raise backup_files.BackupError("some files of deleted productions could not be deleted")
        if not step["more"]:
            return done


async def _old_history(app: Any) -> dict[str, Any]:
    await work_pools.upkeep(idempotency.purge, app.state.settings)
    removed = await work_pools.upkeep(storage_agents.prune_audit_tables, app.state.settings)
    return {"rows": sum(int(item["rows_deleted"]) for item in removed)}


async def _clean_media(app: Any) -> dict[str, Any]:
    settings = app.state.settings
    known = await asyncio.to_thread(storage_upkeep.load, settings)
    choice = storage_upkeep.cleanup_choice(known)
    if not choice["enabled"]:
        return {}
    done = await studio_storage.clean_finished(
        settings, choice["days"], lambda pid: _holding_film(app, pid)
    )
    if done["failed"]:
        raise backup_files.BackupError(f"{done['failed']} media files could not be deleted")
    return done


@asynccontextmanager
async def _holding_film(app: Any, production_id: str) -> AsyncIterator[None]:
    keeper = job_keeper.keeper(app)
    held = await keeper.claim(production_id, "cleanup")
    async with keeper.working(held, lambda exc: f"the clean-up stopped ({type(exc).__name__})"):
        yield


def _wants_cleanup(settings: Any) -> bool:
    return bool(storage_upkeep.cleanup_choice(storage_upkeep.load(settings))["enabled"])


BACKUP: Final = Task("backup", DAILY, "backup", _backup)
RESTORE_TEST: Final = Task(
    "restore_test",
    WEEKLY,
    "restore_test",
    _restore_test,
    lambda _settings: bool(studio_backup.list_backups()),
)
_TASKS: Final[tuple[Task, ...]] = (
    # The backup first: what the others delete is in it.
    BACKUP,
    RESTORE_TEST,
    Task("trash", DAILY, storage_jobs.UPKEEP, _empty_trash),
    Task("history", DAILY, storage_jobs.UPKEEP, _old_history),
    Task(storage_upkeep.MEDIA_CLEANUP, DAILY, storage_jobs.UPKEEP, _clean_media, _wants_cleanup),
)


def start_delay_s() -> float:
    return config.number("STUDIO_UPKEEP_DELAY_SECONDS")


def is_on() -> bool:
    return config.flag("STUDIO_UPKEEP")


# ---------------------------------------------------------------------------
# One run
# ---------------------------------------------------------------------------


def _describe(kind: str, exc: Exception) -> str:
    """For a person; other failures may hold connection details, which stay in the log."""
    if isinstance(exc, backup_files.BackupError | storage_policy.PolicyInvalid):
        return str(exc)
    name = storage_jobs.MAINTENANCE_NAMES.get(kind, kind)
    return f"the {name} stopped ({type(exc).__name__}); the service log has details"


async def begin(
    app: Any,
    kind: str,
    work: Callable[[], Awaitable[dict[str, Any]]],
    *,
    task: Task | None = None,
    anyway: bool = False,
) -> asyncio.Task[None]:
    """Run work on the whole studio in the background, one at a time.

    With ``task`` its record is kept, and it starts only when it is due, or ``anyway``.
    Raises ``JobBusy``, ``NotNeeded`` or ``ShuttingDown``; what happens later is recorded.
    """
    settings = app.state.settings
    keeper = job_keeper.keeper(app)
    only_if = (
        functools.partial(storage_upkeep.take, task=task.name, anyway=anyway) if task else None
    )
    held = await keeper.claim(None, kind, only_if=only_if)
    stop = threading.Event()

    async def _run() -> None:
        reference.current.set(held.job.request_id)  # this task's own context
        backup_files.stop_signal.set(stop)
        try:
            result = await work()
            if task is not None and not held.lost:
                await asyncio.to_thread(
                    storage_upkeep.done, settings, task.name, task.every, result
                )
            elif kind == BACKUP.kind:
                await asyncio.to_thread(storage_upkeep.forgive, settings, BACKUP.name)
        except asyncio.CancelledError:
            stop.set()  # for the thread, which can't be cancelled
            await keeper.end_cancelled(held)
            raise
        except Exception as exc:
            LOGGER.exception("the %s failed", kind)
            error = _describe(kind, exc)
            if task is not None and not held.lost:
                try:
                    await asyncio.to_thread(storage_upkeep.failed, settings, task.name, error)
                except Exception:
                    LOGGER.warning("the failure of %s was not recorded", task.name, exc_info=True)
            await keeper.end(held, "failed", error)
        else:
            await keeper.end(held, "finished", result=result)

    held.task = asyncio.create_task(_run(), name=f"studio-{kind}")
    return held.task


# ---------------------------------------------------------------------------
# The schedule
# ---------------------------------------------------------------------------


def _is_busy(settings: Any) -> bool:
    """Whether a film is being worked on, or anything else holds the studio."""
    return bool(storage_job_views.running_jobs(settings))


async def run_due(app: Any) -> list[str]:
    """Run what is due, one after the other. Returns the names of what ran."""
    settings = app.state.settings
    ran: list[str] = []
    resting = await asyncio.to_thread(storage_upkeep.resting, settings)
    for task in _TASKS:
        if task.name in resting:
            continue
        # Asked again before each: a person may have started filming meanwhile.
        if job_keeper.keeper(app).closing or await asyncio.to_thread(_is_busy, settings):
            break
        if not await work_pools.maintenance(task.wanted, settings):
            continue
        try:
            running = await begin(app, task.kind, _bound(task, app), task=task)
        except storage_jobs.JobBusy, storage_jobs.NotNeeded, job_keeper.ShuttingDown:
            continue
        await asyncio.wait({running})
        ran.append(task.name)
    return ran


def _bound(task: Task, app: Any) -> Callable[[], Awaitable[dict[str, Any]]]:
    return lambda: task.work(app)


async def loop(app: Any) -> None:
    """Look every half minute, starting a few minutes after the studio did."""
    if not is_on():
        LOGGER.warning("the studio's own backups and upkeep are off (STUDIO_UPKEEP)")
        return
    await asyncio.sleep(start_delay_s())
    while True:
        try:
            if getattr(app.state, "db_ready", False):
                await run_due(app)
        except Exception:
            LOGGER.warning("upkeep could not run; trying again", exc_info=True)
        await asyncio.sleep(_LOOK_S)


# ---------------------------------------------------------------------------
# For Settings
# ---------------------------------------------------------------------------


def _wanted(settings: Any, task: Task) -> bool:
    # Without a backup there is nothing to test yet, but the test still belongs on the list.
    return task is RESTORE_TEST or task.wanted(settings)


def overview(settings: Any, *, restoring: bool = False) -> dict[str, Any]:
    """When each task last worked, what went wrong and when it runs next.

    ``restoring``: a restore holds the table of jobs right now, and nothing else runs.
    """
    known = storage_upkeep.load(settings)
    running = [] if restoring else storage_job_views.running_jobs(settings)
    kinds = {job["kind"] for job in running if job["production_id"] is None}
    tasks = []
    for task in _TASKS:
        if not _wanted(settings, task):
            continue
        row = known.get(task.name) or {}
        is_running = task.kind != storage_jobs.UPKEEP and task.kind in kinds
        tasks.append(
            {
                "task": task.name,
                "running": is_running,
                "last_ok_at": row.get("last_ok_at"),
                # Until a run ends, its record says that it broke off.
                "error": None if is_running else row.get("error"),
                "failed_at": None if is_running else row.get("failed_at"),
                "next_run_at": row.get("next_run_at"),
                "result": row.get("result"),
            }
        )
    return {
        "on": is_on(),
        # Nothing starts while a film is being worked on.
        "waiting": any(job["production_id"] for job in running),
        "tasks": tasks,
        "media_cleanup": storage_upkeep.cleanup_choice(known),
    }


def cleanup_preview(settings: Any, days: int) -> dict[str, Any]:
    """Exactly the files that a clean-up after ``days`` days would delete today."""
    films = studio_storage.finished_films(settings, days)
    return {
        "days": days,
        "films": films,
        "files": sum(len(film["files"]) for film in films),
        "bytes": sum(film["bytes"] for film in films),
        "problems": list(studio_storage.policy().problems),
    }

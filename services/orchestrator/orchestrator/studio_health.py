"""studio_health.py: what the Health page says about the studio, each with what to do.

Nothing is measured twice: services come from the checks behind ``/readyz``, backups from the
upkeep's own record and the backup folder, spending from the reservations. Each part has a few
seconds and fails alone, as "can't be checked". The gateway adds itself and the errors.

The disk is the one that holds the backup folder. In the installed app that folder is on the
PC's own drive, which is also where Docker keeps the database and the media by default.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import shutil
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

from shared_runtime import health_items, recent_errors
from shared_runtime.health_items import item
from shared_runtime.version import VERSION

from . import (
    job_keeper,
    readiness,
    render_client,
    storage_job_views,
    storage_jobs,
    storage_spend,
    storage_upkeep,
    studio_backup,
    studio_maintenance,
)
from .protocol_bus_producer import fetch_lane_activity

LOGGER = logging.getLogger(__name__)

Item = dict[str, Any]

ANSWER_S: Final[float] = 3.0
DISK_LOW: Final[int] = 20 * 10**9
DISK_FULL: Final[int] = 5 * 10**9
BACKUP_OLD: Final[timedelta] = timedelta(days=2)
BACKUP_TOO_OLD: Final[timedelta] = timedelta(days=7)
TEST_OLD: Final[timedelta] = timedelta(days=14)
FAILED_LATELY: Final[timedelta] = timedelta(days=7)
VERY_LONG: Final[timedelta] = timedelta(hours=24)
NEAR_CAP: Final[float] = 0.8

# What each job is, after "The" or "the".
_KINDS: Final[dict[str, str]] = {
    "pipeline": "making of a film",
    "shoot": "shoot",
    "qc": "check of the shots",
    "render": "render of a film",
    "producer": "Producer's answer",
    "rights": "rights review",
    "script": "writing of a script",
    "storyboard": "storyboard",
    "notes": "reading of your notes",
    "generate": "making of one shot",
    "draft": "joining of a draft",
    "backup": "backup",
    "restore": "restore of a backup",
    "restore_test": "restore test",
    "upkeep": "clean-up",
    "benchmark": "benchmark of the writing models",
}
_OPEN_SETTINGS: Final[str] = "Open Settings and look at Backups."


# ---------------------------------------------------------------------------
# Everything
# ---------------------------------------------------------------------------


async def snapshot(app: Any, *, redis_ready: bool, db_ready: bool) -> dict[str, Any]:
    """The orchestrator's share of ``GET /v1/operations/health``."""
    settings = app.state.settings
    held = job_keeper.keeper(app).held.values()
    restoring = any(one.job.kind == storage_jobs.RESTORE for one in held)
    parts = [
        _services(settings, redis_ready=redis_ready, db_ready=db_ready),
        _part("disk", "disk", "The free disk space", _in_thread(_disk)),
    ]
    if db_ready and not restoring:
        parts += [
            _part("backup", "backups", "The backups", _in_thread(_backups, settings)),
            _part("jobs", "jobs", "The work in progress", _in_thread(_jobs, settings)),
            _part("spend", "spending", "The spending", _in_thread(_spending, settings)),
        ]
    else:
        why = (
            "A backup is being restored. This comes back when that is done."
            if restoring
            else "The database does not answer."
        )
        parts += [
            _blind("backup", "backups", "The backups", why),
            _blind("restore_test", "backups", "The restore test", why),
            _blind("jobs", "jobs", "The work in progress", why),
            _blind("spend", "spending", "The spending", why),
        ]
    found = await asyncio.gather(*parts)
    return {
        "checked_at": datetime.now(UTC).isoformat(),
        "version": VERSION,
        "items": [one for part in found for one in part],
        "errors": recent_errors.entries(),
    }


def _in_thread(func: Callable[..., list[Item]], *args: Any) -> Callable[[], Awaitable[list[Item]]]:
    return functools.partial(asyncio.to_thread, func, *args)


async def _blind(name: str, area: str, what: str, why: str) -> list[Item]:
    return [item(name, area, "unknown", f"{what} can't be checked right now", why)]


async def _part(
    name: str, area: str, what: str, work: Callable[[], Awaitable[list[Item]]]
) -> list[Item]:
    try:
        return await asyncio.wait_for(work(), ANSWER_S)
    except Exception as exc:
        # Not an error of its own: it would count itself on the page, again each time.
        LOGGER.warning("the health check of %s failed: %s", name, type(exc).__name__)
        return await _blind(name, area, what, "The check did not answer. It is tried again.")


# ---------------------------------------------------------------------------
# Services
# ---------------------------------------------------------------------------


async def _services(settings: Any, *, redis_ready: bool, db_ready: bool) -> list[Item]:
    media, tracing, bus, (worker, worker_version) = await asyncio.gather(
        readiness.probe_object_storage(settings),
        readiness.probe_jaeger_ready(),
        readiness.run_bounded_probe(
            "message bus",
            functools.partial(fetch_lane_activity, settings=settings, timeout=ANSWER_S),
            timeout_seconds=ANSWER_S,
            default=None,
        ),
        _worker(),
    )
    service = health_items.service
    found = [
        service("orchestrator", True, version=VERSION),
        service(
            "postgres",
            db_ready,
            detail="Films, scripts and spending are kept there, so nothing can go on.",
        ),
        service("redis", redis_ready, detail="Pages can't follow the work live without it."),
        service(
            "render-worker",
            worker,
            version=worker_version,
            expected=VERSION,
            detail="No film can be put together without it.",
        ),
        service(
            "protocol-bus-mcp", bus is not None, detail="The Protocol bus page shows nothing new."
        ),
    ]
    if media is not None:
        detail = "Clips and films can't be saved or played without it."
        found.append(service("object-store", media, detail=detail))
    if tracing is not None:
        detail = "Films are not affected. Only the timing records are lost."
        found.append(service("jaeger", tracing, detail=detail))
    return found


async def _worker() -> tuple[bool, str]:
    try:
        return True, await render_client.default_client().version(ANSWER_S)
    except render_client.RenderUnavailable, ValueError:
        return False, ""


# ---------------------------------------------------------------------------
# Disk
# ---------------------------------------------------------------------------


def _disk() -> list[Item]:
    folder: Path = studio_backup.backup_folder()
    while not folder.exists():
        folder = folder.parent
    usage = shutil.disk_usage(folder)
    title = f"{_gb(usage.free)} free"
    detail = f"Of {_gb(usage.total)} on the drive that holds the backups."
    if usage.free >= DISK_LOW:
        return [item("disk", "disk", "ok", title, detail)]
    fix = (
        "Make room on that drive. In Settings, Finished films can delete media that films no "
        "longer use, and films in the trash can be deleted for good."
    )
    if usage.free < DISK_FULL:
        detail += " A film may stop halfway, and backups may fail."
        return [item("disk", "disk", "critical", f"The disk is almost full: {title}", detail, fix)]
    return [item("disk", "disk", "warning", f"The disk is filling up: {title}", detail, fix)]


def _gb(size: int) -> str:
    return f"{size / 10**9:,.1f} GB" if size < 100 * 10**9 else f"{size / 10**9:,.0f} GB"


# ---------------------------------------------------------------------------
# Backups
# ---------------------------------------------------------------------------


def _backups(settings: Any) -> list[Item]:
    overview = studio_maintenance.overview(settings)
    tasks = {task["task"]: task for task in overview["tasks"]}
    now = datetime.now(UTC)
    newest = _newest_backup(_backup_names())
    return [
        _backup(tasks["backup"], newest, now, automatic=overview["on"]),
        _restore_test(tasks["restore_test"], now),
    ]


def _backup_names() -> tuple[str, ...]:
    root = studio_backup.backup_folder()
    return tuple(sorted(path.name for path in root.iterdir())) if root.is_dir() else ()


@functools.lru_cache(maxsize=1)
def _newest_backup(names: tuple[str, ...]) -> str | None:
    """When the newest whole backup was made. Read again only when the folder changed: a list
    of every file is in each backup, and this is asked every few seconds."""
    backups = studio_backup.list_backups() if names else []
    return str(backups[0]["created_at"]) if backups else None


def _backup(task: Item, newest: str | None, now: datetime, *, automatic: bool) -> Item:
    fix = "Open Settings, look at Backups, and choose Back up now."
    age = now - datetime.fromisoformat(newest) if newest else None
    made = f"The newest one was made {_ago(age)}." if age is not None else "There is none yet."

    def say(state: health_items.State, title: str, detail: str, fix: str | None) -> Item:
        return item("backup", "backups", state, title, detail, fix, since=newest)

    if age is not None and age > BACKUP_TOO_OLD:
        return say("critical", "The newest backup is over a week old", made, fix)
    if task["error"]:
        state: health_items.State = "warning" if age is not None else "critical"
        return say(state, "The last automatic backup did not work", made, fix)
    if not automatic:
        words = "STUDIO_UPKEEP switches them off."
        return say("warning", "Automatic backups are off", f"{words} {made}", fix)
    if age is None:
        return say("warning", "Nothing is backed up yet", "It happens by itself once a day.", fix)
    if age > BACKUP_OLD:
        return say("warning", "The newest backup is over two days old", made, fix)
    return say("ok", "The backups are up to date", made, None)


def _restore_test(task: Item, now: datetime) -> Item:
    fix = "Open Settings, look at Backups, and choose Test now."
    passed = task["last_ok_at"]
    age = now - datetime.fromisoformat(passed) if passed else None
    last = f"The last one passed {_ago(age)}." if age is not None else "None has passed yet."

    def say(state: health_items.State, title: str, detail: str, fix: str | None) -> Item:
        return item("restore_test", "backups", state, title, detail, fix, since=passed)

    if task["error"] == storage_upkeep.BROKE_OFF:
        return say("warning", "The last restore test was cut short", last, fix)
    if task["error"]:
        detail = f"The newest backup could not be brought back in a test. {last}"
        return say("critical", "The last restore test did not pass", detail, _OPEN_SETTINGS)
    if age is None:
        words = "Once a week the studio tries its newest backup by itself."
        return say("unknown", "No backup has been tested yet", words, fix)
    if age > TEST_OLD:
        return say("warning", "The last restore test is over two weeks old", last, fix)
    return say("ok", "The newest restore test passed", last, None)


# ---------------------------------------------------------------------------
# Jobs and spending
# ---------------------------------------------------------------------------


def _jobs(settings: Any) -> list[Item]:
    rows = storage_job_views.needing_attention(settings, failed=FAILED_LATELY, long=VERY_LONG)
    if not rows:
        return [item("jobs", "jobs", "ok", "No work is stuck or failed", "Nothing to do.")]
    return [_job(row) for row in rows]


def _job(row: Item) -> Item:
    what = _KINDS.get(row["kind"], "work")
    film = bool(row["production_id"])
    open_it = "Open the film" if film else _OPEN_SETTINGS.removesuffix(".")
    more = {"production_id": row["production_id"], "request_id": row["request_id"]}
    name = f"job:{row['job_id']}"
    if row["problem"] == "failed":
        again = " and start this step again." if film else ", then start it again."
        return item(
            name,
            "jobs",
            "warning",
            f"The {what} {'was cut short' if row['status'] == 'interrupted' else 'failed'}",
            "Nothing has run there since. What was finished before is kept.",
            f"{open_it}{again}",
            since=row["finished_at"],
            **more,
        )
    if row["problem"] == "stuck":
        return item(
            name,
            "jobs",
            "critical",
            f"The {what} is stuck",
            "The part of the studio that did it gives no sign of life.",
            f"It is cleared up by itself within minutes. If this stays: {health_items.START}",
            since=row["started_at"],
            **more,
        )
    return item(
        name,
        "jobs",
        "warning",
        f"The {what} has been running for over a day",
        "It is still going on.",
        f"{open_it}. If nothing moves there, choose Stop and start again." if film else open_it,
        since=row["started_at"],
        **more,
    )


def _spending(settings: Any) -> list[Item]:
    found = [
        _near(
            f"spend:{row['production_id']}",
            "A film",
            "its cap",
            row["committed_usd"],
            row["cap_usd"],
            "Open the film. When it stops at its cap, it asks whether to raise it.",
            production_id=row["production_id"],
        )
        for row in storage_spend.near_caps(settings, NEAR_CAP)
    ]
    month = storage_spend.spend_summary(settings)
    cap, used = month["monthly_cap_usd"], month["settled_usd"] + month["reserved_usd"]
    if cap is not None and used >= NEAR_CAP * cap:
        found.append(
            _near(
                "spend:month",
                "The studio",
                "this month's cap",
                used,
                cap,
                f"Raise {storage_spend.MONTHLY_CAP_ENV} in the studio's settings file and "
                "restart, or carry on next month.",
            )
        )
    if found:
        return found
    detail = f"${used:,.2f} this month" + (f" of ${cap:,.2f}." if cap is not None else ".")
    return [item("spend", "spending", "ok", "No film is close to its cap", detail)]


def _near(name: str, who: str, limit: str, used: float, cap: float, fix: str, **more: Any) -> Item:
    full = used >= cap
    return item(
        name,
        "spending",
        "critical" if full else "warning",
        f"{who} has reached {limit}" if full else f"{who} is close to {limit}",
        f"${used:,.2f} of ${cap:,.2f} is spent or set aside."
        + (" Nothing new is made." if full else ""),
        fix,
        **more,
    )


def _ago(age: timedelta) -> str:
    hours = max(0.0, age.total_seconds() / 3600)
    if hours < 1:
        return "less than an hour ago"
    if hours < 48:
        return "an hour ago" if hours < 2 else f"{int(hours)} hours ago"
    return f"{int(hours // 24)} days ago"

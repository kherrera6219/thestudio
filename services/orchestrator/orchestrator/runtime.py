"""Runtime readiness for the orchestrator: do Redis and the database answer right now?

``runtime_self_heal_loop`` asks both every two seconds and keeps the answers in
``app.state.redis_ready`` and ``app.state.db_ready``. Requests read those and never wait
for a check. The database counts as ready once its schema is applied (once per process,
``app.state.schema_ready``) and for as long as it answers.

theStudio build-out PR 10 removed the software-factory mission intake stream and its
lifecycle engine; productions run through ``routes/productions/`` instead.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import FastAPI

from . import storage, storage_audit, storage_knowledge
from .database_probe import DatabaseProbe
from .migrations import MigrationRefused
from .orchestrator_metrics import DEPENDENCY_READY
from .settings import Settings
from .studio.playbooks import film_pack

try:
    import redis.asyncio as redis
except ModuleNotFoundError:  # pragma: no cover - redis is a runtime dependency
    redis = None  # type: ignore[assignment]  # optional import

LOGGER = logging.getLogger(__name__)
SELF_HEAL_INTERVAL_SECONDS = 2.0
REDIS_ANSWER_SECONDS = 2.0


def _publish_playbooks(settings: Settings) -> None:
    """Put this release's film playbooks in the knowledge lake. The studio runs without them."""
    try:
        pack = film_pack()
        if storage_knowledge.publish(settings, pack):
            LOGGER.info("published film playbooks %s", pack.revision_id)
    except Exception:
        LOGGER.exception("the film playbooks were not published; agents work without the guides")


def _note_spend_settings(settings: Settings) -> None:
    """Log the spending settings if they changed. The studio runs without this entry: the
    person changed a file on the PC, and there is no request to refuse."""
    try:
        storage_audit.note_spend_settings(settings)
    except Exception:
        LOGGER.exception("the activity log did not note the spending settings")


async def redis_answers(client: Any) -> bool:
    """Whether Redis answers a ping in time."""
    try:
        return bool(await asyncio.wait_for(client.ping(), timeout=REDIS_ANSWER_SECONDS))
    except Exception:
        return False


async def _check_redis(app: FastAPI) -> None:
    if redis is not None and getattr(app.state, "redis", None) is None:
        app.state.redis = redis.from_url(app.state.settings.redis_url, decode_responses=True)
    client = getattr(app.state, "redis", None)
    ready = client is not None and await redis_answers(client)
    if app.state.redis_ready and not ready:
        LOGGER.warning("Redis stopped answering")
    app.state.redis_ready = ready
    DEPENDENCY_READY.labels(dependency="redis").set(ready)


async def _ask_database(app: FastAPI) -> None:
    """Return when the database is up to date and answers; raise otherwise."""
    settings: Settings = app.state.settings
    if not getattr(app.state, "schema_ready", False):
        # As long as it takes: a first start copies the data before it updates it.
        await asyncio.to_thread(storage.ensure_db_schema, settings)
        app.state.schema_ready = True
    probe = getattr(app.state, "db_probe", None)
    if probe is None:
        probe = app.state.db_probe = DatabaseProbe(settings)
    await probe.check()
    if not getattr(app.state, "playbooks_offered", False):
        app.state.playbooks_offered = True  # once per process, whatever comes of it
        await asyncio.to_thread(_publish_playbooks, settings)
        await asyncio.to_thread(_note_spend_settings, settings)


async def _check_database(app: FastAPI) -> None:
    try:
        await _ask_database(app)
    except Exception as exc:
        app.state.db_ready = False
        # The loop comes back every few seconds: log each new cause once.
        cause = f"{type(exc).__name__}: {exc}"
        # Only this kind is written for a person; others may hold connection details.
        app.state.db_message = str(exc) if isinstance(exc, MigrationRefused) else None
        if getattr(app.state, "db_error", None) != cause:
            app.state.db_error = cause
            LOGGER.exception("the database is not ready; trying again")
    else:
        if getattr(app.state, "db_error", None) is not None:
            LOGGER.info("the database answers again")
        app.state.db_ready = True
        app.state.db_error = None
        app.state.db_message = None
    DEPENDENCY_READY.labels(dependency="database").set(app.state.db_ready)


def _known(app: FastAPI) -> tuple[bool, bool]:
    return bool(app.state.redis_ready), bool(app.state.db_ready)


async def refresh_runtime(app: FastAPI) -> tuple[bool, bool]:
    """Ask Redis and the database now; return (redis_ready, db_ready)."""
    for flag in ("redis_ready", "db_ready"):
        if getattr(app.state, flag, None) is None:
            setattr(app.state, flag, False)
    lock = getattr(app.state, "startup_lock", None)
    if lock is None:
        lock = app.state.startup_lock = asyncio.Lock()
    async with lock:
        await asyncio.gather(_check_redis(app), _check_database(app))
    return _known(app)


async def ensure_runtime_ready(app: FastAPI) -> tuple[bool, bool]:
    """What the last check found, as (redis_ready, db_ready).

    Asks only when something is missing and no loop is there to ask, as at startup.
    """
    ready = bool(getattr(app.state, "redis_ready", False)) and bool(
        getattr(app.state, "db_ready", False)
    )
    loop_task = getattr(app.state, "self_heal_task", None)
    if ready or (loop_task is not None and not loop_task.done()):
        return _known(app)
    return await refresh_runtime(app)


async def runtime_self_heal_loop(app: FastAPI) -> None:
    """Notice within seconds that Redis or the database went away, or came back."""
    try:
        while True:
            try:
                await refresh_runtime(app)
            except Exception:
                LOGGER.exception("runtime self-heal iteration failed")
            await asyncio.sleep(SELF_HEAL_INTERVAL_SECONDS)
    finally:
        probe = getattr(app.state, "db_probe", None)
        if probe is not None:
            app.state.db_probe = None
            probe.close()

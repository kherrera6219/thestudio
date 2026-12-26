"""Runtime readiness for the orchestrator: Redis, the database schema, and a self-heal loop.

theStudio build-out PR 10 removed the software-factory mission intake stream and its
lifecycle engine; productions run through ``routes/productions/`` instead.
"""

from __future__ import annotations

import asyncio
import logging

from fastapi import FastAPI

from . import storage, storage_knowledge
from .migrations import MigrationRefused
from .settings import Settings
from .studio.playbooks import film_pack

try:
    import redis.asyncio as redis
except ModuleNotFoundError:  # pragma: no cover - redis is a runtime dependency
    redis = None  # type: ignore[assignment]  # optional import

LOGGER = logging.getLogger(__name__)
SELF_HEAL_INTERVAL_SECONDS = 2.0


def _publish_playbooks(settings: Settings) -> None:
    """Put this release's film playbooks in the knowledge lake. The studio runs without them."""
    try:
        pack = film_pack()
        if storage_knowledge.publish(settings, pack):
            LOGGER.info("published film playbooks %s", pack.revision_id)
    except Exception:
        LOGGER.exception("the film playbooks were not published; agents work without the guides")


async def ensure_runtime_ready(app: FastAPI) -> tuple[bool, bool]:
    """Connect Redis and apply the database schema once; return (redis_ready, db_ready)."""
    settings: Settings = app.state.settings

    lock = getattr(app.state, "startup_lock", None)
    if lock is None:
        lock = asyncio.Lock()
        app.state.startup_lock = lock
    if getattr(app.state, "redis_ready", None) is None:
        app.state.redis_ready = False
    if getattr(app.state, "db_ready", None) is None:
        app.state.db_ready = False

    async with lock:
        redis_client = getattr(app.state, "redis", None)
        redis_ready = bool(getattr(app.state, "redis_ready", False))
        db_ready = bool(getattr(app.state, "db_ready", False))

        if redis is not None and redis_client is None:
            redis_client = redis.from_url(settings.redis_url, decode_responses=True)
            app.state.redis = redis_client

        if redis_client is not None and not redis_ready:
            try:
                redis_ready = bool(await redis_client.ping())
            except Exception:
                redis_ready = False
            app.state.redis_ready = redis_ready

        if not db_ready:
            try:
                await asyncio.to_thread(storage.ensure_db_schema, settings)
                db_ready = True
                app.state.db_error = None
                app.state.db_message = None
            except Exception as exc:
                db_ready = False
                # The self-heal loop comes back every few seconds: log each new cause once.
                cause = f"{type(exc).__name__}: {exc}"
                # Only this kind is written for a person; others may hold connection details.
                app.state.db_message = str(exc) if isinstance(exc, MigrationRefused) else None
                if getattr(app.state, "db_error", None) != cause:
                    app.state.db_error = cause
                    LOGGER.exception("the database is not ready; trying again")
            app.state.db_ready = db_ready
            if db_ready:
                await asyncio.to_thread(_publish_playbooks, settings)

        return redis_ready, db_ready


async def runtime_self_heal_loop(app: FastAPI) -> None:
    """Keep retrying readiness so a late Redis or Postgres is picked up without a restart."""
    while True:
        try:
            await ensure_runtime_ready(app)
        except asyncio.CancelledError:
            raise
        except Exception:
            LOGGER.exception("runtime self-heal iteration failed")
        await asyncio.sleep(SELF_HEAL_INTERVAL_SECONDS)

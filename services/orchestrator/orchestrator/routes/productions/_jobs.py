"""Background jobs: one at a time per production, with failures kept on the production."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any, cast

from fastapi import HTTPException, Request

from ... import storage_productions as sp
from ... import (
    studio_generation,
    studio_render,
)
from ...studio import changes
from ...studio import production_records as pr

LOGGER = logging.getLogger(__name__)


def busy_productions(app: Any) -> dict[str, str]:
    """Which job holds each production right now (one at a time per production)."""
    busy = getattr(app.state, "studio_busy", None)
    if busy is None:
        busy = {}
        app.state.studio_busy = busy
    return busy


def claim(app: Any, pid: str, job: str) -> None:
    """Hold the production for one job, or answer 409 if another job holds it.

    Shoots, QC, production runs, renders, storyboards and media cleanup all
    claim the same hold, so two of them can never generate (and pay for) the
    same shots at once.
    """
    maintenance = getattr(app.state, "maintenance_job", None)
    if maintenance and maintenance["kind"] == "restore" and maintenance["status"] == "running":
        raise HTTPException(status_code=409, detail="a backup is being restored; wait for it")
    busy = busy_productions(app)
    holder = busy.get(pid)
    if holder is not None:
        raise HTTPException(
            status_code=409,
            detail=f"the studio is already working on this production ({holder})",
        )
    busy[pid] = job


def release_claim(app: Any, pid: str, job: str) -> None:
    busy = busy_productions(app)
    if busy.get(pid) == job:
        busy.pop(pid, None)


def _claim_task(app: Any, pid: str, job: str, task: asyncio.Task[Any]) -> None:
    """Keep the hold until a background job's task ends."""
    task.add_done_callback(lambda _done: release_claim(app, pid, job))


def _failure_message(exc: Exception) -> str:
    """What the console says about a run that broke off.

    The studio's own errors are written for people. Any other error's text can be a bare
    key, or a connection string, so only its type is shown; the log has the rest.
    """
    ours = type(exc).__module__.startswith("orchestrator.")
    if (ours or type(exc) in {LookupError, RuntimeError, ValueError}) and str(exc).strip():
        return str(exc)[:500]
    return f"an unexpected error ended the run ({type(exc).__name__}); the service log has details"


def in_background(
    app: Any, pid: str, name: str, run: Callable[[], Any]
) -> asyncio.Task[dict[str, Any]]:
    """Run a claimed job; a failure is logged and kept on the production as ``metadata[name]``."""

    async def _guarded() -> dict[str, Any]:
        try:
            return cast("dict[str, Any]", await run())
        except Exception as exc:
            LOGGER.exception("%s for %s failed", name, pid)
            failure = {"status": "failed", "error": _failure_message(exc)}
            await asyncio.to_thread(
                lambda: sp.update_production(app.state.settings, pid, metadata={name: failure})
            )
            return failure

    task = asyncio.create_task(_guarded(), name=f"studio-{name}-{pid}")
    _claim_task(app, pid, name, task)
    return task


def settle_notes_first(production: dict[str, Any]) -> None:
    """Filming goes on once the user has agreed to what their notes change and cost."""
    if production["status"] == "in_production" and changes.open_notes(production["metadata"]):
        raise HTTPException(
            status_code=409,
            detail="your notes are waiting: agree to the changes in the screening room first",
        )


def shoot_tasks(app: Any) -> dict[str, asyncio.Task[Any]]:
    tasks = getattr(app.state, "studio_shoots", None)
    if tasks is None:
        tasks = {}
        app.state.studio_shoots = tasks
    return tasks


def render_tasks(app: Any) -> dict[str, asyncio.Task[Any]]:
    tasks = getattr(app.state, "studio_renders", None)
    if tasks is None:
        tasks = {}
        app.state.studio_renders = tasks
    return tasks


def pipeline_tasks(app: Any) -> dict[str, asyncio.Task[Any]]:
    tasks = getattr(app.state, "studio_pipelines", None)
    if tasks is None:
        tasks = {}
        app.state.studio_pipelines = tasks
    return tasks


def media_clients(vault: dict[str, str]) -> tuple[Any, Any]:
    try:
        registry = studio_generation.registry_for(vault)
        client = studio_render.default_client()
    except (LookupError, studio_render.RenderUnavailable) as exc:
        raise HTTPException(status_code=503, detail=str(exc).strip("'\"")) from exc
    return registry, client


async def start_run(
    request: Request, pid: str, wait: bool, name: str, run: Callable[[], Any]
) -> dict[str, Any]:
    tasks = pipeline_tasks(request.app)
    claim(request.app, pid, name)
    if wait:
        try:
            report = await run()
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
        except pr.ProductionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except studio_render.RenderUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except studio_render.RenderFailed as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        finally:
            release_claim(request.app, pid, name)
        return {"production_id": pid, "running": False, **report}
    tasks[pid] = in_background(request.app, pid, name, run)
    return {"production_id": pid, "running": True, "status": "started"}

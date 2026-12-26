"""Background jobs: one at a time per production, with failures kept on the production.

``storage_jobs`` holds who is working on what; ``job_keeper`` keeps this process's leases.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any, cast

from fastapi import HTTPException, Request

from shared_runtime.api_error_answers import ApiProblem

from ... import (
    job_keeper,
    job_stop,
    storage_jobs,
    studio_generation,
    studio_render,
)
from ... import storage_productions as sp
from ...studio import changes
from ...studio import production_records as pr
from ._shared import call

LOGGER = logging.getLogger(__name__)


def refuse_when_closing(app: Any) -> None:
    """Answer 503 for new work once the studio is shutting down."""
    try:
        job_keeper.keeper(app).refuse_when_closing()
    except job_keeper.ShuttingDown as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


async def claim(
    app: Any, pid: str, kind: str, request: dict[str, Any] | None = None
) -> job_keeper.Held:
    """Hold the production for one job, or answer 409 if another job holds it.

    Shoots, QC, production runs, renders, storyboards and media cleanup all claim the same
    hold, so two of them can never generate (and pay for) the same shots at once, not even
    from two orchestrators on one database. ``request`` is kept with the job: never put keys
    in it. 503 while the studio shuts down.
    """
    refuse_when_closing(app)
    try:
        return await job_keeper.keeper(app).claim(pid, kind, request)
    except storage_jobs.JobBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc


def working(app: Any, held: job_keeper.Held) -> AbstractAsyncContextManager[job_keeper.Held]:
    """Do a claimed job inside this request; the hold ends with the block."""
    return job_keeper.keeper(app).working(held, failure_message)


@asynccontextmanager
async def holding(app: Any, pid: str, kind: str) -> AsyncIterator[job_keeper.Held]:
    """Claim the production, and hold it while the block runs. 409 when a person stops it."""
    try:
        async with working(app, await claim(app, pid, kind)) as held:
            yield held
    except job_stop.StopRequested:
        raise ApiProblem(
            409, "stopped, as you asked; start it again when you are ready", code="stopped"
        ) from None


async def running_kind(request: Request, pid: str) -> str | None:
    """Which job holds the production right now, in this process or another."""
    job = await call(request, storage_jobs.running_job, pid)
    return job["kind"] if job else None


def failure_message(exc: Exception) -> str:
    """What the console says about a run that broke off.

    The studio's own errors are written for people. Any other error's text can be a bare
    key, or a connection string, so only its type is shown; the log has the rest.
    """
    if isinstance(exc, _Reported):
        return str(exc)
    if isinstance(exc, HTTPException) and isinstance(exc.detail, str):
        return exc.detail[:500]
    ours = type(exc).__module__.startswith("orchestrator.")
    if (ours or type(exc) in {LookupError, RuntimeError, ValueError}) and str(exc).strip():
        return str(exc)[:500]
    return f"an unexpected error ended the run ({type(exc).__name__}); the service log has details"


class _Reported(Exception):
    """A run broke off and the production says so."""

    def __init__(self, failure: dict[str, Any]) -> None:
        super().__init__(failure["error"])
        self.failure = failure


def in_background(
    app: Any, held: job_keeper.Held, name: str, run: Callable[[], Any]
) -> asyncio.Task[dict[str, Any]]:
    """Run a claimed job; a failure is logged and kept on the production as ``metadata[name]``."""
    pid = str(held.job.production_id)

    async def _logged() -> dict[str, Any]:
        """The report is written while the job still runs, so nobody reads an older one."""
        try:
            return cast("dict[str, Any]", await run())
        except Exception as exc:
            LOGGER.exception("%s for %s failed", name, pid)
            failure = {"status": "failed", "error": failure_message(exc)}
            await asyncio.to_thread(
                lambda: sp.update_production(app.state.settings, pid, metadata={name: failure})
            )
            raise _Reported(failure) from exc

    async def _guarded() -> dict[str, Any]:
        try:
            async with working(app, held):
                return await _logged()
        except _Reported as exc:
            return exc.failure
        except job_stop.StopRequested:
            return {"status": "stopped"}

    task = asyncio.create_task(_guarded(), name=f"studio-{name}-{pid}")
    # From here on a shutdown ends this task, not the request that started it.
    held.task = task
    return task


def settle_notes_first(production: dict[str, Any]) -> None:
    """Filming goes on once the user has agreed to what their notes change and cost."""
    if production["status"] == "in_production" and changes.open_notes(production["metadata"]):
        raise HTTPException(
            status_code=409,
            detail="your notes are waiting: agree to the changes in the screening room first",
        )


def run_tasks(app: Any) -> dict[str, asyncio.Task[Any]]:
    """The newest background task per production in this process (a task needs a reference).

    Whether something runs is answered by ``storage_jobs``, never by this.
    """
    tasks = getattr(app.state, "studio_tasks", None)
    if tasks is None:
        tasks = {}
        app.state.studio_tasks = tasks
    return tasks


def media_clients(vault: dict[str, str]) -> tuple[Any, Any]:
    try:
        registry = studio_generation.registry_for(vault)
        client = studio_render.default_client()
    except (LookupError, studio_render.RenderUnavailable) as exc:
        raise HTTPException(status_code=503, detail=str(exc).strip("'\"")) from exc
    return registry, client


async def start_run(
    request: Request,
    held: job_keeper.Held,
    wait: bool,
    name: str,
    run: Callable[[], Any],
) -> dict[str, Any]:
    """Run a claimed job: to its end when ``wait``, otherwise in the background."""
    pid = str(held.job.production_id)
    if wait:
        try:
            async with working(request.app, held):
                report = await run()
        except job_stop.StopRequested:
            report = {"status": "stopped"}
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
        except pr.ProductionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except studio_render.RenderUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except studio_render.RenderFailed as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {"production_id": pid, "running": False, **report}
    run_tasks(request.app)[pid] = in_background(request.app, held, name, run)
    return {"production_id": pid, "running": True, "status": "started"}

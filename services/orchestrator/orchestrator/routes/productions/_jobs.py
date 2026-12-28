"""Background jobs: one at a time per production, with failures kept on the production.

``storage_jobs`` holds who is working on what; ``job_keeper`` keeps this process's leases.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any, Final, cast

from fastapi import Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from shared_runtime import reference
from shared_runtime.api_error_answers import ApiProblem

from ... import (
    job_keeper,
    job_stop,
    render_client,
    storage_job_views,
    storage_jobs,
    studio_generation,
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
    app: Any, pid: str | None, kind: str, request: dict[str, Any] | None = None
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
async def holding(
    app: Any, pid: str | None, kind: str, request: dict[str, Any] | None = None
) -> AsyncIterator[job_keeper.Held]:
    """Claim the production, and hold it while the block runs. 409 when a person stops it."""
    try:
        async with working(app, await claim(app, pid, kind, request)) as held:
            yield held
    except job_stop.StopRequested:
        raise ApiProblem(
            409, "stopped, as you asked; start it again when you are ready", code="stopped"
        ) from None


async def running_kind(request: Request, pid: str) -> str | None:
    """Which job holds the production right now, in this process or another."""
    job = await call(request, storage_job_views.running_job, pid)
    return job["kind"] if job else None


async def _wants_no_wait(prefer: str = Header(default="", max_length=200)) -> bool:
    """``Prefer: respond-async`` (RFC 7240)."""
    wishes = {wish.split(";")[0].strip().lower() for wish in prefer.split(",")}
    return "respond-async" in wishes


# On the slow steps: whether the caller goes on without waiting for the end.
NO_WAIT_DEP: Any = Depends(_wants_no_wait)
# In ``run_tasks``: the job that works for no production.
STUDIO: Final[str] = "studio"


async def run_step(
    request: Request,
    pid: str | None,
    kind: str,
    no_wait: bool,
    work: Callable[[], Awaitable[Any]],
    asked: dict[str, Any] | None = None,
) -> Any:
    """Do one slow step as a job: to its end, or with ``no_wait`` in the background.

    In the background it goes on when the page is closed. It keeps its result on the
    production itself, and when it breaks off ``storage_job_views.broken_step`` says why, with
    ``asked``. Never put keys in ``asked``.
    """
    app = request.app
    if not no_wait:
        async with holding(app, pid, kind, asked):
            return await work()
    held = await claim(app, pid, kind, asked)

    async def _to_its_end() -> dict[str, Any]:
        try:
            async with working(app, held):
                await work()
        except job_stop.StopRequested:
            return {"status": "stopped"}
        except Exception as exc:
            LOGGER.exception("the %s step of %s failed", kind, pid or "the studio")
            return _failure(exc)
        return {"status": "finished"}

    # From here on a shutdown ends this task, not the request that started it.
    held.task = asyncio.create_task(_to_its_end(), name=f"studio-{kind}-{pid or STUDIO}")
    run_tasks(app)[pid or STUDIO] = held.task
    started = {"production_id": pid, "kind": kind, "running": True, "status": "started"}
    return JSONResponse(started, status_code=202)


# While a production is in one of these, the end of such a step still matters.
_STEP_OF: Final[dict[str, frozenset[str]]] = {
    "producer": frozenset({"draft"}),
    "rights": frozenset({"draft"}),
    "script": frozenset({"brief_locked"}),
    "storyboard": frozenset({"brief_locked", "in_production"}),
    "shot": frozenset({"brief_locked"}),
    "language": frozenset({"in_production", "in_review", "delivered"}),
    "publishing": frozenset({"in_review", "delivered"}),
    "repair": frozenset({"in_production", "in_review"}),
    "picture": frozenset({"draft", "brief_locked", "in_production", "in_review"}),
    "notes": frozenset({"in_production"}),
    "draft": frozenset({"in_production"}),
}


def asked_of(job: dict[str, Any]) -> dict[str, Any]:
    """What a step was asked, in the person's words. ``picked``: from the question cards."""
    given = job["request"] if job["kind"] in _STEP_OF else {}
    text = str(given.get("message") or given.get("notes") or "")
    return {"text": text, "picked": bool(given.get("answers"))}


def step_problem(status: str, job: dict[str, Any] | None) -> dict[str, Any] | None:
    """Why the last step did not get to its end, and what it was asked, for the person who
    comes back to the page. ``job`` is ``storage_job_views.broken_step``."""
    if job is None or status not in _STEP_OF.get(job["kind"], {status}):
        return None
    return {
        "kind": job["kind"],
        "how": job["status"],
        "error": job["error"] or "",
        "at": job["finished_at"],
        "asked": asked_of(job),
        # Finds the step in the logs.
        "request_id": job.get("request_id") or "",
    }


def failure_message(exc: Exception) -> str:
    """What the console says about a run that broke off.

    The studio's own errors are written for people. Any other error's text can be a bare
    key, or a connection string, so only its type is shown; the log has the rest.
    """
    if isinstance(exc, _Reported):
        return str(exc)
    if isinstance(exc, HTTPException):
        detail = exc.detail.get("message") if isinstance(exc.detail, dict) else exc.detail
        if isinstance(detail, str):
            return detail[:500]
    ours = type(exc).__module__.startswith("orchestrator.")
    if (ours or type(exc) in {LookupError, RuntimeError, ValueError}) and str(exc).strip():
        return str(exc)[:500]
    return f"an unexpected error ended the run ({type(exc).__name__}); the service log has details"


def _failure(exc: Exception) -> dict[str, Any]:
    """How a run broke off, with the number that finds it in the logs."""
    return {
        "status": "failed",
        "error": failure_message(exc),
        "request_id": reference.current.get(),
    }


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
            failure = _failure(exc)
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
        client = render_client.default_client()
    except (LookupError, render_client.RenderUnavailable) as exc:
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
        except render_client.RenderUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except render_client.RenderFailed as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {"production_id": pid, "running": False, **report}
    run_tasks(request.app)[pid] = in_background(request.app, held, name, run)
    return {"production_id": pid, "running": True, "status": "started"}

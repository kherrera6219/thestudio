"""job_keeper.py: this process's side of the studio's jobs.

``storage_jobs`` holds the truth; the keeper holds the jobs that run here. It renews their
leases, notices when one is lost or asked to stop, closes the jobs of processes that are
gone, and brings running work to an orderly end when the studio shuts down.

What happens when the database is away: running work goes on, and nothing new that costs
money starts once the lease has run out (``job_fence``). The lease is renewed as soon as the
database is back, unless another process has closed the job by then; only that ends the run
here.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import socket
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any, Final

from shared_runtime import config, reference
from shared_runtime.logging_config import audit_log

from . import job_stop, storage_jobs
from .job_fence import Job, current_job
from .spend_settling import finish
from .studio import activity

LOGGER = logging.getLogger(__name__)

SHUT_DOWN: Final[str] = "theStudio was shut down"
BROKE_OFF: Final[str] = "the work was cut short"
# After the grace time: how long cancelled work gets to write its spend records. With
# uvicorn's --timeout-graceful-shutdown it has to fit in compose's stop_grace_period.
SETTLE_S: Final[float] = 6.0
_TICK_S: Final[float] = 1.0
# How often the holder looks whether another process was asked to stop its jobs.
STOP_POLL_S: Final[float] = 2.0


def heartbeat_s() -> float:
    return config.number("STUDIO_JOB_HEARTBEAT_SECONDS")


def sweep_s() -> float:
    return config.number("STUDIO_JOB_SWEEP_SECONDS")


def grace_s() -> float:
    return config.number("STUDIO_SHUTDOWN_GRACE_SECONDS")


def _running_loop() -> asyncio.AbstractEventLoop | None:
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


class ShuttingDown(RuntimeError):
    """No new work is taken: the studio is about to stop."""

    api_code = "shutting_down"


class Held:
    """One job that runs in this process."""

    def __init__(self, job: Job) -> None:
        self.job = job
        # The task to cancel when the job must end.
        self.task: asyncio.Task[Any] | None = asyncio.current_task()
        self.renewed = time.monotonic()
        self.step = ""
        # Why it was cancelled, for its record.
        self.reason = ""
        self.stopping = job_stop.StopSignal()
        self.lost = False
        # Its end is being written: that its row is closed is our own doing.
        self.ending = False

    def stop(self, now: bool = False) -> None:
        """A person pressed Stop: start nothing new. ``now``: do not wait for sent orders."""
        self.stopping.ask()
        if now and not self.stopping.now:
            self.stopping.now = True
            self.cancel(job_stop.STOPPED)

    def cancel(self, reason: str) -> None:
        self.reason = self.reason or reason
        if self.task is not None and not self.task.done():
            loop = self.task.get_loop()
            if loop is _running_loop():
                self.task.cancel()
            else:  # a request on another loop (tests, tools)
                loop.call_soon_threadsafe(self.task.cancel)


class JobKeeper:
    """The jobs of one orchestrator process."""

    def __init__(self, settings: Callable[[], Any]) -> None:
        self._settings = settings
        self.owner = f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self.held: dict[str, Held] = {}
        # Jobs that ended while the database was away: their record is still to be written.
        self._unwritten: dict[str, tuple[Job, str, str | None, dict[str, Any] | None]] = {}
        self.closing = False
        self._looked = 0.0

    # --- one job --------------------------------------------------------------

    def refuse_when_closing(self) -> None:
        if self.closing:
            raise ShuttingDown("theStudio is shutting down; start this again when it is back")

    async def claim(
        self,
        production_id: str | None,
        kind: str,
        request: dict[str, Any] | None = None,
        only_if: Callable[[Any], bool] | None = None,
    ) -> Held:
        """Hold a production (or the whole studio) for one job.

        Raises ``storage_jobs.JobBusy``, ``storage_jobs.NotNeeded`` or ``ShuttingDown``.
        """
        self.refuse_when_closing()

        def work() -> None:
            made.append(
                storage_jobs.claim(
                    self._settings(),
                    production_id,
                    kind,
                    owner=self.owner,
                    request=request,
                    only_if=only_if,
                )
            )

        made: list[Job] = []
        try:
            await finish(work)
        except asyncio.CancelledError:
            for job in made:
                await self._write_end(job, "interrupted", BROKE_OFF, None)
            raise
        held = Held(made[0])
        self.held[held.job.job_id] = held
        with reference.using(held.job.request_id):
            audit_log("job_started", job=held.job.job_id, kind=kind)
        return held

    async def end(
        self,
        held: Held,
        status: str,
        error: str | None = None,
        result: dict[str, Any] | None = None,
    ) -> None:
        """Let go of a job. Never raises for a database that is away: it is written later."""
        held.ending = True
        try:
            if not held.lost:
                await self._write_end(held.job, status, error, result)
        finally:
            self.held.pop(held.job.job_id, None)

    async def end_cancelled(self, held: Held) -> None:
        if held.stopping.asked:
            await self.end(held, "stopped", held.reason or job_stop.STOPPED)
        else:
            await self.end(held, "interrupted", held.reason or BROKE_OFF)

    async def _write_end(
        self, job: Job, status: str, error: str | None, result: dict[str, Any] | None
    ) -> None:
        try:
            with reference.using(job.request_id):
                await finish(
                    storage_jobs.finish, self._settings(), job, status, error=error, result=result
                )
                audit_log("job_ended", job=job.job_id, kind=job.kind, status=status)
        except Exception:
            with reference.using(job.request_id):
                LOGGER.warning("could not record the end of job %s; trying again", job.job_id)
            self._unwritten[job.job_id] = (job, status, error, result)

    @asynccontextmanager
    async def working(
        self, held: Held, describe: Callable[[Exception], str]
    ) -> AsyncIterator[Held]:
        """Do a claimed job's work: everything inside belongs to it, and it ends with it.

        ``job_stop.StopRequested`` leaves when a person stopped it, also after "Stop now".
        """
        held.task = asyncio.current_task()
        token = current_job.set(held.job)
        stopping = job_stop.current_stop.set(held.stopping)
        number = reference.current.set(held.job.request_id or reference.current.get())
        try:
            yield held
        except job_stop.StopRequested:
            await self.end(held, "stopped", job_stop.STOPPED)
            raise
        except asyncio.CancelledError:
            await self.end_cancelled(held)
            if held.stopping.now and held.reason == job_stop.STOPPED and held.task is not None:
                # The cancellation was the stop itself; whoever started this gets an answer.
                held.task.uncancel()
                raise job_stop.StopRequested from None
            raise
        except Exception as exc:
            await self.end(held, "failed", describe(exc))
            raise
        else:
            await self.end(held, "finished")
        finally:
            reference.current.reset(number)
            job_stop.current_stop.reset(stopping)
            current_job.reset(token)
            self.held.pop(held.job.job_id, None)

    # --- the loop -------------------------------------------------------------

    async def run(self) -> None:
        """Renew this process's leases and close the jobs that others left behind."""
        swept = 0.0
        while True:
            try:
                await self.write_ends()
                await self.look_for_stops()
                due = time.monotonic() - swept >= sweep_s()
                # Every own lease before a sweep: after a database outage, or when the PC
                # was asleep, they have run out too, and these jobs are alive.
                await self.renew_all(everything=due)
                if due:
                    swept = time.monotonic()
                    await self.sweep()
            except Exception:
                # The database is away or restarting; ``ensure_runtime_ready`` reports it.
                LOGGER.warning("a job heartbeat failed; trying again", exc_info=True)
            await asyncio.sleep(min(_TICK_S, heartbeat_s(), sweep_s()))

    async def write_ends(self) -> None:
        for job_id, (job, status, error, result) in list(self._unwritten.items()):
            with reference.using(job.request_id):
                await finish(
                    storage_jobs.finish, self._settings(), job, status, error=error, result=result
                )
            self._unwritten.pop(job_id, None)

    async def look_for_stops(self) -> None:
        """Pass on what a person asked of a job here through another process."""
        if not self.held or time.monotonic() - self._looked < STOP_POLL_S:
            return
        self._looked = time.monotonic()
        asked = await asyncio.to_thread(storage_jobs.stops_asked, self._settings(), [*self.held])
        for job_id, now in asked.items():
            if held := self.held.get(job_id):
                held.stop(now)

    async def renew_all(self, *, everything: bool = False) -> None:
        active = activity.snapshot(linger_s=0)
        for held in list(self.held.values()):
            if held.ending:
                continue
            pid = held.job.production_id or ""
            step = activity.doing(pid)
            due = everything or time.monotonic() - held.renewed >= heartbeat_s()
            # A new step is recorded at once, so an interrupted run can say where it was.
            if not due and step in {"", held.step}:
                continue
            asked = time.monotonic()
            ours = await asyncio.to_thread(
                storage_jobs.renew,
                self._settings(),
                held.job,
                step=step,
                roles=sorted(code for code, pids in active.items() if pid and pid in pids),
            )
            if held.ending or held.job.job_id not in self.held:
                continue  # it ended meanwhile
            if not ours:
                with reference.using(held.job.request_id):
                    LOGGER.error("job %s was closed by another process", held.job.job_id)
                held.lost = True
                held.cancel("another process took over")
                continue
            held.renewed, held.step = asked, step or held.step

    async def sweep(self) -> None:
        """Close the jobs of processes that are gone."""
        for job in await asyncio.to_thread(storage_jobs.recover_expired, self._settings()):
            with reference.using(job["request_id"] or ""):
                LOGGER.warning(
                    "the %(kind)s of %(production_id)s was interrupted (%(job_id)s)",
                    {**job, "production_id": job["production_id"] or "the whole studio"},
                )

    # --- shutting down --------------------------------------------------------

    async def drain(self, grace: float) -> None:
        """Take no new work, give running work ``grace`` seconds, then end it properly."""
        self.closing = True
        if self.held:
            LOGGER.warning("shutting down: %d job(s) running, up to %gs", len(self.held), grace)
        await self._wait_until_idle(grace)
        for held in list(self.held.values()):
            held.cancel(SHUT_DOWN)
        await self._wait_until_idle(SETTLE_S)
        for held in list(self.held.values()):
            # It did not end by itself; its open orders count at their estimate.
            with reference.using(held.job.request_id):
                LOGGER.error("job %s did not stop in time", held.job.job_id)
            await self.end(held, "interrupted", SHUT_DOWN)
        try:
            await self.write_ends()
        except Exception:
            LOGGER.warning("a job's end was not recorded; its lease runs out instead")

    async def _wait_until_idle(self, seconds: float) -> None:
        until = time.monotonic() + seconds
        # Jobs end on whichever loop their request runs on, so there is no one event to await.
        while self.held and (left := until - time.monotonic()) > 0:  # noqa: ASYNC110
            await asyncio.sleep(min(0.1, left))


def keeper(app: Any) -> JobKeeper:
    """The app's keeper, made at first use."""
    found = getattr(app.state, "job_keeper", None)
    if found is None:
        found = JobKeeper(lambda: getattr(app.state, "settings", None))
        app.state.job_keeper = found
    return found


def drain_on_sigterm(app: Any) -> None:
    """On SIGTERM keep answering while running work ends, then let the server shut down.

    The server's own handler closes its sockets at once, so the console would only see a
    studio that is gone. A second signal goes straight to the server. Without a server's
    handler to pass the signal on to (tests, tools) nothing is installed.
    """
    server = signal.getsignal(signal.SIGTERM)
    if threading.current_thread() is not threading.main_thread() or not callable(server):
        return
    loop = asyncio.get_running_loop()
    jobs = keeper(app)
    started: list[asyncio.Task[None]] = []

    async def drain_then_stop() -> None:
        try:
            await jobs.drain(grace_s())
        finally:
            server(signal.SIGTERM, None)

    def on_term(signum: int, frame: Any) -> None:
        if jobs.closing:
            server(signum, frame)
            return
        jobs.closing = True
        loop.call_soon_threadsafe(lambda: started.append(loop.create_task(drain_then_stop())))

    signal.signal(signal.SIGTERM, on_term)

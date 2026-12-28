"""job_fence.py: which job the running code belongs to, and the proof that it still holds it.

A job is a row in ``studio_jobs`` (``storage_jobs.py``). Its id and token travel with the
work in a context variable, so ``storage_spend`` can refuse new paid work from a process
that lost the job, however deep in the call stack the work starts.
"""

from __future__ import annotations

import logging
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from shared_runtime import config

from . import job_stop
from .studio import production_records as pr

LOGGER = logging.getLogger(__name__)


def lease_s() -> float:
    """How long a job stays held without a word from its process."""
    return config.number("STUDIO_JOB_LEASE_SECONDS")


class JobLost(pr.ProductionError):
    """This process no longer holds the job it is working on, so it may not spend."""


@dataclass(frozen=True, slots=True)
class Job:
    """A claimed job."""

    job_id: str
    token: int
    kind: str
    production_id: str | None = None
    # The reference number of the request that started it, for every line it writes.
    request_id: str = ""


# Set for everything a claimed job does, threads included. Empty for work without a job:
# the Producer chat, a single generation, the benchmark.
current_job: ContextVar[Job | None] = ContextVar("studio_current_job", default=None)

# The lease is still held, and whether a person pressed Stop. Parameters: job id, token.
HELD = """
    SELECT stop_requested_at IS NOT NULL FROM studio_jobs
    WHERE job_id = %s AND token = %s AND status = 'running' AND lease_until > clock_timestamp()
"""


def check_held(cur: Any) -> Job | None:
    """The current job. ``JobLost`` when its lease ran out or another process closed it;
    ``job_stop.StopRequested`` when a person asked it to stop."""
    job = current_job.get()
    if job is None:
        return None
    cur.execute(HELD, (job.job_id, job.token))
    row = cur.fetchone()
    if row is None:
        raise JobLost("this run lost its hold on the production, so it starts nothing new")
    if row[0]:
        raise job_stop.refuse()
    return job

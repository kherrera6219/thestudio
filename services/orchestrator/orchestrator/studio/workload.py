"""Which studio roles are working on which productions, and what waits on the operator.

Pure functions over production records (the API shape from ``storage_productions``).
The heartbeat loop and the operations views use them; the roles' own work comes from
``activity.snapshot()``, so the Agents page shows only what is really running.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Final

from .roster import STUDIO_ROSTER, is_online

# Statuses a production is still being worked in. ``delivered`` and ``cancelled`` are done.
ACTIVE_STATUSES: Final[tuple[str, ...]] = ("draft", "brief_locked", "in_production", "in_review")

# The only ones of them that can wait on a person (see ``waiting_reason``).
MAY_WAIT: Final[tuple[str, ...]] = ("in_production", "in_review")

# Production-run outcomes (``metadata.pipeline.status``) that stop for a person.
_WAITING_RUN_STATUSES: Final[frozenset[str]] = frozenset(
    {
        "needs_decision",
        "shoot_needs_decision",
        "shoot_stopped_at_cap",
        "shoot_refused",
        "shoot_partial",
    }
)


def production_id(production: Mapping[str, Any]) -> str:
    return str(production.get("production_id") or "")


def production_status(production: Mapping[str, Any]) -> str:
    return str(production.get("status") or "")


def run_status(production: Mapping[str, Any]) -> str:
    """The last production run's outcome, or ``""`` when it has not run.

    ``production`` is a whole one, or the summary a list holds.
    """
    if "run_status" in production:
        return str(production["run_status"] or "")
    metadata = production.get("metadata")
    if not isinstance(metadata, Mapping):
        return ""
    pipeline = metadata.get("pipeline")
    if not isinstance(pipeline, Mapping):
        return ""
    return str(pipeline.get("status") or "")


def waiting_reason(production: Mapping[str, Any], run: str = "") -> str | None:
    """Why a production waits on the operator: ``decision``, ``screening`` or None.

    ``run`` is the status of its newest run (``storage_backlog.read``): while one is
    running nothing waits, and one that was interrupted or stopped waits for a person to
    carry on.
    """
    status = production_status(production)
    if status not in ACTIVE_STATUSES or run == "running":
        return None
    if status == "in_production" and (
        run in {"interrupted", "stopped"} or run_status(production) in _WAITING_RUN_STATUSES
    ):
        return "decision"
    if status == "in_review":
        return "screening"
    return None


def work_by_role(
    active: Mapping[str, Iterable[str]], *, progress: int | None = None
) -> dict[str, list[str]]:
    """Map every studio role to the sorted ids of the productions it is working on.

    ``active`` is ``activity.snapshot()``: what is really running, by short code. Roles
    that are not online yet (their build-out PR has not landed) get no work.
    """
    work: dict[str, list[str]] = {}
    for agent in STUDIO_ROSTER:
        online = (
            is_online(agent.agent_id) if progress is None else is_online(agent.agent_id, progress)
        )
        work[agent.agent_id] = sorted(active.get(agent.short_code, ())) if online else []
    return work


def with_jobs(
    active: Mapping[str, Iterable[str]], jobs: Iterable[Mapping[str, Any]]
) -> dict[str, set[str]]:
    """``active`` plus the roles that other processes report on their running jobs."""
    found = {code: set(ids) for code, ids in active.items()}
    for job in jobs:
        for code in job.get("roles") or []:
            found.setdefault(str(code), set()).add(str(job.get("production_id") or ""))
    return found


def backlog(
    productions: Iterable[Mapping[str, Any]],
    runs: Mapping[str, str] | None = None,
    *,
    counts: Mapping[str, int],
) -> dict[str, Any]:
    """Counts by status, plus the productions that wait on the operator and why.

    ``productions`` need only be those that can wait (``MAY_WAIT``), ``counts`` is about all,
    and ``runs`` the status of the newest run of each of them.
    """
    statuses = (*ACTIVE_STATUSES, "delivered", "cancelled")
    counts = {status: int(counts.get(status, 0)) for status in statuses}
    waiting: list[dict[str, str]] = []
    for production in productions:
        reason = waiting_reason(production, (runs or {}).get(production_id(production), ""))
        if reason is not None:
            waiting.append(
                {
                    "production_id": production_id(production),
                    "title": str(production.get("title") or ""),
                    "reason": reason,
                    "since": str(production.get("updated_at") or ""),
                }
            )
    waiting.sort(key=lambda item: (item["since"], item["production_id"]))
    return {
        "status_counts": counts,
        "active": sum(counts[status] for status in ACTIVE_STATUSES),
        "waiting_on_you": waiting,
    }


def activity_events(productions: Iterable[Mapping[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Newest-first production activity for the operations feed."""
    events = [
        {
            "production_id": production_id(production),
            "title": str(production.get("title") or ""),
            "event_type": f"PRODUCTION_{production_status(production).upper()}",
            "previous_state": None,
            "new_state": production_status(production).upper(),
            "run_status": run_status(production) or None,
            "ts": str(production.get("updated_at") or ""),
        }
        for production in productions
        if production_id(production)
    ]
    events.sort(key=lambda event: event["ts"] or "", reverse=True)
    return events[: max(0, int(limit))]

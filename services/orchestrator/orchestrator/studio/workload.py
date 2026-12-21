"""Which studio roles are working on which productions, and what waits on the operator.

Pure functions over production records (the API shape from ``storage_productions``).
The heartbeat loop and the operations views use them so the Agents page shows real
production work instead of the software factory's missions.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Final

from .roster import STUDIO_ROSTER, is_online

# Statuses a production is still being worked in. ``delivered`` and ``cancelled`` are done.
ACTIVE_STATUSES: Final[tuple[str, ...]] = ("draft", "brief_locked", "in_production", "in_review")

_STORY: Final[frozenset[str]] = frozenset(
    {"HEAD_WRITER", "SCRIPT_EDITOR", "SCREENWRITER", "DIALOGUE", "HOOK_WRITER", "RESEARCHER"}
)
_ART: Final[frozenset[str]] = frozenset(
    {"PRODUCTION_DESIGNER", "ART_REVIEWER", "CHARACTER_DESIGNER", "ENVIRONMENT_DESIGNER"}
)
_CAMERA: Final[frozenset[str]] = frozenset(
    {"DP", "CONTINUITY", "SHOT_PHOTOREAL", "SHOT_STYLIZED", "SHOT_ANIMATION", "PERFORMANCE", "VFX"}
)

# The roles each stage of a production keeps busy, by short code.
ROLES_BY_STATUS: Final[Mapping[str, frozenset[str]]] = {
    # The Producer interviews the user; Legal screens the brief; the Line Producer prices it.
    "draft": frozenset({"PRODUCER", "LEGAL", "LINE_PRODUCER", "AUDIENCE"}),
    # Story writes the script and storyboard against the locked brief.
    "brief_locked": frozenset(
        {"PRODUCER", "DIRECTOR", "LINE_PRODUCER", "LEGAL", "STORYBOARD", "ARCHIVIST", "AUDIENCE"}
    )
    | _STORY,
    # References, shots, voice and music, checked by continuity, QC and safety.
    "in_production": frozenset(
        {
            "DIRECTOR",
            "LINE_PRODUCER",
            "LEGAL",
            "VOICE",
            "COMPOSER",
            "SOUND_EFFECTS",
            "CREATIVE_QC",
            "SAFETY",
            "VERSION_KEEPER",
            "RENDER_WRANGLER",
        }
    )
    | _ART
    | _CAMERA,
    # The cut, the mix, the masters and the screening.
    "in_review": frozenset(
        {
            "PRODUCER",
            "DIRECTOR",
            "POST_SUPERVISOR",
            "MIX_REVIEWER",
            "EDITOR",
            "COLORIST",
            "TITLES",
            "TECHNICAL_QC",
            "CREATIVE_QC",
            "PACKAGER",
            "VERSION_KEEPER",
        }
    ),
}

# Production-run outcomes (``metadata.pipeline.status``) that stop for a person.
_WAITING_RUN_STATUSES: Final[frozenset[str]] = frozenset(
    {"needs_decision", "shoot_needs_decision", "shoot_stopped_at_cap", "shoot_partial"}
)


def production_id(production: Mapping[str, Any]) -> str:
    return str(production.get("production_id") or "")


def production_status(production: Mapping[str, Any]) -> str:
    return str(production.get("status") or "")


def run_status(production: Mapping[str, Any]) -> str:
    """The last production run's outcome, or ``""`` when it has not run."""
    metadata = production.get("metadata")
    if not isinstance(metadata, Mapping):
        return ""
    pipeline = metadata.get("pipeline")
    if not isinstance(pipeline, Mapping):
        return ""
    return str(pipeline.get("status") or "")


def waiting_reason(production: Mapping[str, Any]) -> str | None:
    """Why a production waits on the operator: ``decision``, ``screening`` or None."""
    status = production_status(production)
    if status not in ACTIVE_STATUSES:
        return None
    if status == "in_production" and run_status(production) in _WAITING_RUN_STATUSES:
        return "decision"
    if status == "in_review":
        return "screening"
    return None


def _is_working(production: Mapping[str, Any]) -> bool:
    """True when the studio, not the operator, holds the production right now."""
    return production_status(production) in ACTIVE_STATUSES and waiting_reason(production) is None


def work_by_role(
    productions: Iterable[Mapping[str, Any]],
    *,
    progress: int | None = None,
) -> dict[str, list[str]]:
    """Map every studio role to the sorted ids of the productions it is working on.

    Roles that are not online yet (their build-out PR has not landed) get no work, and a
    production that waits on the operator keeps no role busy.
    """
    by_code: dict[str, set[str]] = {}
    for production in productions:
        pid = production_id(production)
        if not pid or not _is_working(production):
            continue
        for code in ROLES_BY_STATUS.get(production_status(production), frozenset()):
            by_code.setdefault(code, set()).add(pid)

    work: dict[str, list[str]] = {}
    for agent in STUDIO_ROSTER:
        online = (
            is_online(agent.agent_id) if progress is None else is_online(agent.agent_id, progress)
        )
        ids = by_code.get(agent.short_code, set()) if online else set()
        work[agent.agent_id] = sorted(ids)
    return work


def backlog(productions: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Counts by status, plus the productions that wait on the operator and why."""
    counts = dict.fromkeys((*ACTIVE_STATUSES, "delivered", "cancelled"), 0)
    waiting: list[dict[str, str]] = []
    for production in productions:
        status = production_status(production)
        if status in counts:
            counts[status] += 1
        reason = waiting_reason(production)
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

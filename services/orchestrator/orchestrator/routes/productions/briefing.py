"""The brief: estimate, Producer chat, rights review and lock."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from shared_runtime.api_error_answers import ApiProblem

from ... import (
    storage_audit,
    studio_intake,
)
from ... import storage_productions as sp
from ...auth import AuthContext
from ...studio import activity, producer, rights
from ...studio.brief import normalize_brief
from ...studio.cost import estimate_from_runtime
from .._deps import INTERNAL_AUTH_DEP, MUTATION_AUTH_DEP
from ._jobs import NO_WAIT_DEP, run_step
from ._shared import ONE_MODE_DEP, call, route_id, with_vault

router = APIRouter()


class BriefLockRequest(BaseModel):
    cost_cap_usd: float = Field(ge=0)
    # Optional: the server prices the brief itself and keeps the higher figure.
    cost_estimate_usd: float | None = Field(default=None, ge=0)
    # Accepted from older callers and not used: the key says who locked it.
    locked_by: str = Field(default="", max_length=160)
    # A written sign-off that lets a brief lock without a clear model rights review.
    rights_override_note: str | None = Field(default=None, max_length=2000)


class ProducerMessage(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    # Used only until the production has a saved conversation of its own.
    history: list[dict[str, Any]] = Field(default_factory=list, max_length=40)
    # Picks from the question cards, keyed by question id.
    answers: dict[str, str] = Field(default_factory=dict, max_length=20)
    # Provider keys for this call only; never stored.
    vault: dict[str, str] = Field(default_factory=dict)


class RightsReviewRequest(BaseModel):
    vault: dict[str, str] = Field(default_factory=dict)


def brief_review(
    raw_brief: dict[str, Any], title: str, tier: str
) -> tuple[dict[str, Any], list[str]]:
    """Normalize a submitted brief and collect what the Producer still has to resolve."""
    if not raw_brief:
        return {}, ["no brief yet"]
    brief, issues = normalize_brief({"title": title, **with_tier(raw_brief, tier)})
    return brief.to_dict(), list(dict.fromkeys(issues))


def with_tier(raw_brief: dict[str, Any], tier: str) -> dict[str, Any]:
    """The brief with its tier: its own, else what its runtime means, else ``tier``.

    A production starts as a Short before anyone has said how long it is, so its stored
    tier must not overrule a length the brief names.
    """
    if raw_brief.get("tier") or raw_brief.get("target_runtime_s"):
        return raw_brief
    return {**raw_brief, "tier": tier}


def runtime_estimate(production: dict[str, Any]) -> dict[str, Any]:
    """The Line Producer's estimate before a shot list exists."""
    brief = production.get("brief") or {}
    runtime = production.get("target_runtime_s") or brief.get("target_runtime_s") or 0
    estimate = estimate_from_runtime(
        float(runtime or 0),
        studio_intake.studio_rates(),
        characters=len(brief.get("characters") or []) or 1,
        locations=len(brief.get("locations") or []) or 1,
    )
    return {
        "basis": "runtime",
        "total_usd": estimate.total_usd,
        "lines": estimate.lines,
        "planned_shots": estimate.shots,
        "runtime_s": estimate.runtime_s,
    }


@router.get("/internal/productions/{production_id}/estimate")
async def get_estimate(
    request: Request,
    production_id: str,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    pid = route_id(production_id, "production_id")
    production = await call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    return {"production_id": pid, **runtime_estimate(production)}


async def _draft(request: Request, pid: str) -> dict[str, Any]:
    current = await call(request, sp.get_production, pid)
    if current is None:
        raise HTTPException(status_code=404, detail="production not found")
    if current["status"] != "draft":
        raise HTTPException(status_code=409, detail="the brief is locked; re-open it to change it")
    return current


@router.post("/internal/productions/{production_id}/producer", dependencies=[ONE_MODE_DEP])
async def producer_message(
    request: Request,
    production_id: str,
    payload: ProducerMessage,
    no_wait: bool = NO_WAIT_DEP,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> Any:
    """One turn of the Producer chat. Updates the draft brief and returns what is open."""
    pid = route_id(production_id, "production_id")
    await _draft(request, pid)
    asked = payload.model_dump(include={"message", "answers"}, exclude_defaults=True)
    return await run_step(
        request, pid, "producer", no_wait, lambda: _producer_turn(request, pid, payload), asked
    )


async def _producer_turn(request: Request, pid: str, payload: ProducerMessage) -> dict[str, Any]:
    # Read while the production is held, so the turn before this one is in it.
    current = await _draft(request, pid)
    saved = producer.stored_conversation(current.get("metadata"))
    with activity.for_production(pid), activity.saying("thinking about your message"):
        turn = await with_vault(
            payload.vault,
            lambda: studio_intake.producer_turn(
                brief={"title": current["title"], **(current["brief"] or {})},
                message=payload.message,
                history=saved.get("chat") or payload.history,
                answers=payload.answers,
            ),
        )
    runtime = turn.brief.get("target_runtime_s")
    try:
        runtime_value = float(runtime) if runtime not in (None, "") else None
    except TypeError, ValueError:
        runtime_value = None
    new_runtime = runtime_value if runtime_value and runtime_value > 0 else None
    estimate = runtime_estimate(
        {
            "brief": turn.brief,
            "target_runtime_s": new_runtime or current.get("target_runtime_s"),
        }
    )
    updated = await call(
        request,
        sp.update_production,
        pid,
        brief=turn.brief,
        tier=normalize_brief(with_tier(turn.brief, current["tier"]))[0].tier,
        title=str(turn.brief.get("title") or "").strip() or None,
        target_runtime_s=new_runtime,
        metadata={
            "producer": {
                **producer.conversation_after(
                    current.get("metadata"),
                    payload.message,
                    turn,
                    datetime.now(UTC).isoformat(),
                ),
                "estimate": estimate,
            }
        },
    )
    checked = rights.review_from_dict(updated["metadata"].get("rights_review"))
    if checked and checked.digest != rights.text_digest(updated["brief"]):
        # The check was of the brief before this turn. The page must ask for a new one.
        await call(request, sp.update_production, pid, metadata={"rights_review": None})
    return {
        "production_id": pid,
        **turn.to_dict(),
        "estimate": estimate,
    }


@router.post("/internal/productions/{production_id}/rights-review", dependencies=[ONE_MODE_DEP])
async def rights_review(
    request: Request,
    production_id: str,
    payload: RightsReviewRequest,
    no_wait: bool = NO_WAIT_DEP,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> Any:
    """Legal and Clearances reviews the current brief; the verdict binds to its digest."""
    pid = route_id(production_id, "production_id")

    async def review() -> dict[str, Any]:
        current = await call(request, sp.get_production, pid)
        if current is None:
            raise HTTPException(status_code=404, detail="production not found")
        with activity.for_production(pid), activity.saying("checking the rights"):
            found = await with_vault(
                payload.vault, lambda: studio_intake.review_rights(current["brief"])
            )
        verdict = found.to_dict()
        await call(request, sp.update_production, pid, metadata={"rights_review": verdict})
        return {"production_id": pid, **verdict}

    return await run_step(request, pid, "rights", no_wait, review)


@router.post("/internal/productions/{production_id}/lock-brief")
async def lock_brief(
    request: Request,
    production_id: str,
    payload: BriefLockRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    pid = route_id(production_id, "production_id")
    current = await call(request, sp.get_production, pid)
    if current is None:
        raise HTTPException(status_code=404, detail="production not found")
    normalized, issues = brief_review(current["brief"], current["title"], current["tier"])
    issues = [issue for issue in issues if not producer.is_rights_issue(issue)]
    review = rights.review_from_dict(current["metadata"].get("rights_review"))
    rights_problems = rights.lock_blockers(
        review,
        rights.text_digest(current["brief"]),
        override_note=payload.rights_override_note,
    )
    if issues or rights_problems:
        raise ApiProblem(
            409,
            code="brief_not_ready",
            detail={
                "message": "the brief can't lock yet",
                "brief_issues": issues,
                "rights_issues": rights_problems,
            },
        )
    if normalized["tier"] != current["tier"]:
        await call(request, sp.update_production, pid, tier=normalized["tier"])
    estimate = runtime_estimate(current)
    total = max(estimate["total_usd"], payload.cost_estimate_usd or 0.0)
    extra: dict[str, Any] = {"estimate_at_lock": estimate}
    if payload.rights_override_note:
        extra["rights_override"] = {
            "note": payload.rights_override_note.strip(),
            "by": storage_audit.acting_as(),
        }
    return await call(
        request,
        sp.lock_production_brief,
        pid,
        cost_estimate_usd=total,
        cost_cap_usd=payload.cost_cap_usd,
        metadata=extra,
    )

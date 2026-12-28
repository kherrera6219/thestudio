"""The storyboard before the filming: a person changes a shot and sees the new price."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ... import studio_plan
from ...auth import AuthContext
from ...studio import activity
from ...studio import production_records as pr
from .._deps import MUTATION_AUTH_DEP
from ._jobs import NO_WAIT_DEP, run_step
from ._shared import ONE_MODE_DEP, route_id, with_vault

router = APIRouter()


class ShotEdit(BaseModel):
    shot_id: str = Field(min_length=1, max_length=128)
    # Only what changes. An empty text takes the words away.
    description: str | None = Field(default=None, max_length=3000)
    camera: str | None = Field(default=None, max_length=300)
    dialogue: str | None = Field(default=None, max_length=1000)
    narration: str | None = Field(default=None, max_length=1000)
    duration_s: float | None = Field(default=None, gt=0, le=60)
    # Provider keys for this call only; never stored.
    vault: dict[str, str] = Field(default_factory=dict)


@router.post("/internal/productions/{production_id}/edit-shot", dependencies=[ONE_MODE_DEP])
async def edit_shot(
    request: Request,
    production_id: str,
    payload: ShotEdit,
    no_wait: bool = NO_WAIT_DEP,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> Any:
    """Change one shot of the script. Legal reads the new words and the film is priced again.

    Over the cap the production waits for ``approve-estimate``, as after a new script.
    """
    pid = route_id(production_id, "production_id")
    sid = route_id(payload.shot_id, "shot_id")
    fields = payload.model_dump(exclude={"shot_id", "vault"}, exclude_none=True)
    settings = request.app.state.settings

    async def edit() -> dict[str, Any]:
        with activity.for_production(pid):
            record = await with_vault(
                payload.vault, lambda: studio_plan.edit_shot(settings, pid, sid, fields)
            )
        kept = {k: record.get(k) for k in ("status", "estimate", "storyboard", "cost_hold")}
        return {"production_id": pid, "shot_id": sid, **kept}

    return await answered(run_step(request, pid, "shot", no_wait, edit))


async def answered(work: Any) -> Any:
    """The rule errors of a step as HTTP answers."""
    try:
        return await work
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
    except pr.ProductionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

"""The cut in a person's own hands: the timeline of a film that was cut once."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ... import (
    job_keeper,
    render_client,
    studio_generation,
    studio_render,
    studio_repair,
    studio_timeline,
)
from ... import storage_productions as sp
from ...auth import AuthContext
from ...studio import activity
from .._deps import INTERNAL_AUTH_DEP, MUTATION_AUTH_DEP
from ._jobs import NO_WAIT_DEP, claim, failure_message, run_step, settle_notes_first, start_run
from ._shared import ONE_MODE_DEP, answered, call, route_id, with_vault
from .generation import refused_as_http

router = APIRouter()


class TimelineItem(BaseModel):
    shot_id: str = Field(min_length=1, max_length=128)
    # Another take of the shot; leave it out to keep the one that plays now.
    asset_id: str | None = Field(default=None, max_length=128)
    in_s: float = Field(default=0, ge=0, le=600)
    duration_s: float = Field(gt=0, le=600)
    # How it follows the shot before it: a cut, a fade over it, or down to black and up.
    enter: str = Field(default="cut", pattern="^(cut|fade|black)$")
    enter_s: float = Field(default=0.5, ge=0.1, le=2)


class TimelineMusic(BaseModel):
    level_db: float = Field(default=0, ge=-12, le=12)
    # Lower while somebody speaks.
    duck: bool = True


class TimelineRequest(BaseModel):
    # Every shot of the film in its new order. None at all brings the studio's own cut back.
    items: list[TimelineItem] = Field(default_factory=list, max_length=400)
    music: TimelineMusic = Field(default_factory=TimelineMusic)
    wait: bool = False


@router.get("/internal/productions/{production_id}/timeline")
async def get_timeline(
    request: Request, production_id: str, _: AuthContext = INTERNAL_AUTH_DEP
) -> dict[str, Any]:
    """The shots of the cut in order, with their takes and trims, and the music's level."""
    pid = route_id(production_id, "production_id")
    if await call(request, sp.get_production, pid) is None:
        raise HTTPException(status_code=404, detail="production not found")
    found: dict[str, Any] = await answered(studio_timeline.state(request.app.state.settings, pid))
    return found


@router.post("/internal/productions/{production_id}/timeline", status_code=202)
async def cut_again(
    request: Request,
    production_id: str,
    payload: TimelineRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Save the timeline and cut the film that way. Nothing is filmed, so it costs nothing."""
    pid = route_id(production_id, "production_id")
    production = await call(request, sp.get_production, pid)
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    settle_notes_first(production)
    try:
        client = render_client.default_client()
    except render_client.RenderUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    settings = request.app.state.settings
    held = await claim(request.app, pid, "render", {"allow_gaps": False})
    items = [item.model_dump() for item in payload.items]
    try:
        await answered(studio_timeline.save(settings, pid, items, payload.music.model_dump()))
    except BaseException as exc:
        why = failure_message(exc) if isinstance(exc, Exception) else "it was stopped"
        await job_keeper.keeper(request.app).end(held, "failed", why)
        raise
    return await start_run(
        request,
        held,
        payload.wait,
        "render",
        lambda: studio_render.run_render(settings, pid, client=client),
    )


class RepairRequest(BaseModel):
    shot_id: str = Field(min_length=1, max_length=128)
    # What should be different, such as "make the lamp blue".
    instruction: str = Field(min_length=3, max_length=1000)
    # Provider keys for this call only; never stored.
    vault: dict[str, str] = Field(default_factory=dict)


@router.post("/internal/productions/{production_id}/repair-shot", dependencies=[ONE_MODE_DEP])
async def repair_shot(
    request: Request,
    production_id: str,
    payload: RepairRequest,
    no_wait: bool = NO_WAIT_DEP,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> Any:
    """Change one thing in a shot's clip. Paid like filming its seconds; the clip before stays."""
    pid = route_id(production_id, "production_id")
    sid = route_id(payload.shot_id, "shot_id")
    settings = request.app.state.settings

    async def repair() -> Any:
        with refused_as_http(), activity.for_production(pid):
            registry = studio_generation.registry_for(payload.vault)
            return await with_vault(
                payload.vault,
                lambda: studio_repair.repair_shot(
                    settings, pid, sid, payload.instruction, registry, payload.vault
                ),
            )

    asked = {"message": payload.instruction}
    return await run_step(request, pid, "repair", no_wait, repair, asked)

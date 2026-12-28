"""What a film is made to look like: a person's own pictures and the cast of earlier films."""

from __future__ import annotations

import base64
import binascii
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ... import storage_productions as sp
from ... import studio_own_pictures
from ...auth import AuthContext
from ...studio import activity, looks, own_pictures
from .._deps import INTERNAL_AUTH_DEP, MUTATION_AUTH_DEP
from ._jobs import NO_WAIT_DEP, holding, run_step
from ._shared import ONE_MODE_DEP, answered, call, route_id, with_vault

router = APIRouter()

# In base64, which is a third larger.
MAX_PICTURE_CHARS = own_pictures.MAX_BYTES * 4 // 3 + 4


class OwnPictureRequest(BaseModel):
    kind: str = Field(pattern="^(character|location|product|style)$")
    # Who or what it shows, by its name in the film. A look needs none.
    name: str = Field(default="", max_length=120)
    picture_base64: str = Field(min_length=1, max_length=MAX_PICTURE_CHARS)
    # The person says that the picture is theirs to use and shows no real person.
    rights_confirmed: bool = False
    # Provider keys for this call only; never stored.
    vault: dict[str, str] = Field(default_factory=dict)


class CastRequest(BaseModel):
    # A character or place of the library (``GET /internal/studio/references``).
    asset_id: str = Field(min_length=1, max_length=128)
    # Its name in this film; leave it out to keep its own.
    name: str = Field(default="", max_length=120)


class SeriesRequest(BaseModel):
    # Films of one series share their look, cast and places. Empty takes the film out.
    series: str = Field(default="", max_length=120)


class LookRequest(BaseModel):
    # A look of ``GET /internal/studio/looks``. Empty: the studio's own look again.
    look_id: str = Field(default="", max_length=60)


@router.get("/internal/studio/looks")
async def list_looks(_: AuthContext = INTERNAL_AUTH_DEP) -> dict[str, Any]:
    """The ready-made looks, lenses and camera moves."""
    return {"looks": list(looks.LOOKS), "camera": list(looks.CAMERA)}


@router.post("/internal/productions/{production_id}/look")
async def pick_look(
    request: Request,
    production_id: str,
    payload: LookRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Follow a ready-made look from the next picture on. It costs nothing."""
    pid = route_id(production_id, "production_id")
    async with holding(request.app, pid, "cast"):
        look = await answered(
            studio_own_pictures.pick_look(request.app.state.settings, pid, payload.look_id)
        )
    return {"production_id": pid, "look": look}


@router.post("/internal/productions/{production_id}/own-picture", dependencies=[ONE_MODE_DEP])
async def add_own_picture(
    request: Request,
    production_id: str,
    payload: OwnPictureRequest,
    no_wait: bool = NO_WAIT_DEP,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> Any:
    """Take a person's own picture as a reference, once Legal has looked at it."""
    pid = route_id(production_id, "production_id")
    if not payload.rights_confirmed:
        raise HTTPException(
            status_code=400,
            detail="confirm that the picture is yours to use and shows no real person",
        )
    try:
        data = base64.b64decode(payload.picture_base64, validate=True)
    except binascii.Error as exc:
        raise HTTPException(status_code=400, detail="the picture did not arrive whole") from exc
    picture = own_pictures.OwnPicture(payload.kind, payload.name.strip() or payload.kind, data)
    settings = request.app.state.settings

    async def add() -> dict[str, Any]:
        with activity.for_production(pid):
            asset = await with_vault(
                payload.vault, lambda: studio_own_pictures.add(settings, pid, picture)
            )
        return {"production_id": pid, "asset": asset}

    try:
        return await answered(run_step(request, pid, "picture", no_wait, add))
    except own_pictures.PictureUnchecked as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/internal/productions/{production_id}/cast")
async def cast_from_library(
    request: Request,
    production_id: str,
    payload: CastRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Use a character or place of an earlier film, with its picture and voice. Free."""
    pid = route_id(production_id, "production_id")
    aid = route_id(payload.asset_id, "asset_id")
    async with holding(request.app, pid, "cast"):
        asset = await answered(
            studio_own_pictures.cast(request.app.state.settings, pid, aid, payload.name)
        )
    return {"production_id": pid, "asset": asset}


@router.post("/internal/productions/{production_id}/series")
async def set_series(
    request: Request,
    production_id: str,
    payload: SeriesRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Make the film an episode of a series, or start one. Only while it is a draft."""
    pid = route_id(production_id, "production_id")
    series = " ".join(payload.series.split())
    async with holding(request.app, pid, "cast"):
        production = await call(request, sp.get_production, pid)
        if production is None:
            raise HTTPException(status_code=404, detail="production not found")
        brief = {"title": production["title"], **(production["brief"] or {}), "series": series}
        await call(request, sp.update_production, pid, brief=brief)
    return {"production_id": pid, "series": series}

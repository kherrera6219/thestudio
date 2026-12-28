"""What a film is made to look like: own pictures, ready-made looks and the cast of other films."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field

from shared_runtime.api_answers import CheckedRoute

from .. import proxy
from .editing import _forward
from .productions import VaultBody, _mutate, _read

router = APIRouter(tags=["productions"], route_class=CheckedRoute)


class OwnPictureBody(VaultBody):
    kind: str = Field(pattern="^(character|location|product|style)$")
    # Who or what it shows, by its name in the film. A look needs none.
    name: str = Field(default="", max_length=120)
    # A PNG, JPEG or WebP of at most 4 MB.
    picture_base64: str = Field(min_length=1, max_length=5_592_410)
    # The person says that the picture is theirs to use and shows no real person.
    rights_confirmed: bool = False


class CastBody(BaseModel):
    # A character or place of the library (``GET /v1/studio/references``).
    asset_id: str = Field(min_length=1, max_length=128)
    # Its name in this film; leave it out to keep its own.
    name: str = Field(default="", max_length=120)


class SeriesBody(BaseModel):
    # Films of one series share their look, cast and places. Empty takes the film out.
    series: str = Field(default="", max_length=120)


class LookBody(BaseModel):
    # A look of ``GET /v1/studio/looks``. Empty: the studio's own look again.
    look_id: str = Field(default="", max_length=60)


@router.get("/v1/studio/looks")
async def looks(
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Any:
    """The ready-made looks, lenses and camera moves."""
    _read(x_api_key, authorization)
    return await proxy.get_internal("/internal/studio/looks")


@router.post("/v1/productions/{production_id}/look")
async def pick_look(
    production_id: str,
    body: LookBody,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Any:
    """Follow a ready-made look from the next picture on. It costs nothing."""
    _mutate(x_api_key, authorization)
    return await _forward(production_id, "look", body)


@router.post("/v1/productions/{production_id}/own-picture")
async def add_own_picture(
    production_id: str,
    body: OwnPictureBody,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Any:
    """Take a person's own picture as a reference, once Legal has looked at it."""
    _mutate(x_api_key, authorization)
    return await _forward(production_id, "own-picture", body, slow=True)


@router.post("/v1/productions/{production_id}/cast")
async def cast_from_library(
    production_id: str,
    body: CastBody,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Any:
    """Use a character or place of an earlier film, with its picture and voice. Free."""
    _mutate(x_api_key, authorization)
    return await _forward(production_id, "cast", body)


@router.post("/v1/productions/{production_id}/series")
async def set_series(
    production_id: str,
    body: SeriesBody,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Any:
    """Make the film an episode of a series, or start one. Only while it is a draft."""
    _mutate(x_api_key, authorization)
    return await _forward(production_id, "series", body)

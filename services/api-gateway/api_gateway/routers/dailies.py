"""An unfinished film: its draft, and the plan for the shots that are filmed again."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field

from shared_runtime.api_answers import CheckedRoute

from .productions import VaultBody, _mutate, _post, _safe

router = APIRouter(tags=["productions"], route_class=CheckedRoute)

MAX_NOTE_CHARS = 1000


class FilmNoteBody(BaseModel):
    text: str = Field(default="", max_length=MAX_NOTE_CHARS)


class ClipChoiceBody(BaseModel):
    choice: Literal["accept", "change", "refilm", "leave_out", "put_back"]
    note: str = Field(default="", max_length=MAX_NOTE_CHARS)


@router.post("/v1/productions/{production_id}/draft")
async def draft(
    production_id: str,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Any:
    """Join the clips there are, rejected ones too, into one video to watch. Costs nothing."""
    _mutate(x_api_key, authorization)
    return await _post(f"/internal/productions/{_safe(production_id)}/draft", {}, slow=True)


@router.post("/v1/productions/{production_id}/fix-plan")
async def fix_plan(
    production_id: str,
    body: VaultBody,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Any:
    """What carrying on films, why, and what it costs. Changes and pays nothing."""
    _mutate(x_api_key, authorization)
    return await _post(f"/internal/productions/{_safe(production_id)}/fix-plan", body.model_dump())


@router.post("/v1/productions/{production_id}/film-note")
async def film_note(
    production_id: str,
    body: FilmNoteBody,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Any:
    """Keep the client's note for every clip that is filmed or reviewed from now on."""
    _mutate(x_api_key, authorization)
    return await _post(f"/internal/productions/{_safe(production_id)}/film-note", body.model_dump())


@router.post("/v1/productions/{production_id}/shots/{shot_id}/choice")
async def clip_choice(
    production_id: str,
    shot_id: str,
    body: ClipChoiceBody,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Any:
    """Accept a clip, order a change or a new take, or leave the shot out. Pays nothing."""
    _mutate(x_api_key, authorization)
    return await _post(
        f"/internal/productions/{_safe(production_id)}/shots/{_safe(shot_id)}/choice",
        body.model_dump(),
    )

"""Editing router: what a person changes on a film themselves, before and after the filming.

Every route needs mutation access and forwards to the orchestrator's route of the same name.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field

from shared_runtime.api_answers import CheckedRoute

from .productions import VaultBody, _mutate, _post, _safe

router = APIRouter(tags=["productions"], route_class=CheckedRoute)


class ShotEditBody(VaultBody):
    shot_id: str = Field(min_length=1, max_length=128)
    # Only what changes. An empty text takes the words away.
    description: str | None = Field(default=None, max_length=3000)
    camera: str | None = Field(default=None, max_length=300)
    dialogue: str | None = Field(default=None, max_length=1000)
    narration: str | None = Field(default=None, max_length=1000)
    duration_s: float | None = Field(default=None, gt=0, le=60)


class StoryboardBody(VaultBody):
    # Only these shots; leave it out for every shot that has no frame yet.
    shot_ids: list[str] = Field(default_factory=list, max_length=500)
    # Draw the frames of ``shot_ids`` again although they are there.
    redraw: bool = False


async def _forward(production_id: str, step: str, body: BaseModel, *, slow: bool = False) -> Any:
    path = f"/internal/productions/{_safe(production_id)}/{step}"
    return await _post(path, body.model_dump(exclude_none=True), slow=slow)


@router.post("/v1/productions/{production_id}/edit-shot")
async def edit_shot(
    production_id: str,
    body: ShotEditBody,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Any:
    """Change one shot before the filming: Legal reads it and the film is priced again."""
    _mutate(x_api_key, authorization)
    return await _forward(production_id, "edit-shot", body, slow=True)


@router.post("/v1/productions/{production_id}/storyboard/generate")
async def draw_storyboard(
    production_id: str,
    body: StoryboardBody,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Any:
    """Draw the storyboard, one paid picture for each shot that has none yet."""
    _mutate(x_api_key, authorization)
    return await _forward(production_id, "storyboard/generate", body, slow=True)

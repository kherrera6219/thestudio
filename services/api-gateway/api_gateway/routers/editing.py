"""Editing router: what a person changes on a film themselves, before and after the filming.

Every route needs mutation access and forwards to the orchestrator's route of the same name.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Header, Response
from pydantic import BaseModel, Field

from shared_runtime.api_answers import CheckedRoute

from .. import proxy
from .productions import VaultBody, _mutate, _post, _read, _safe, zip_answer

router = APIRouter(tags=["productions"], route_class=CheckedRoute)


class ShotEditBody(VaultBody):
    shot_id: str = Field(min_length=1, max_length=128)
    # Only what changes. An empty text takes the words away.
    description: str | None = Field(default=None, max_length=3000)
    camera: str | None = Field(default=None, max_length=300)
    dialogue: str | None = Field(default=None, max_length=1000)
    narration: str | None = Field(default=None, max_length=1000)
    duration_s: float | None = Field(default=None, gt=0, le=60)
    # The shot as comic panels, in order. A panel without words is taken out; none at all
    # have the Storyboard Artist plan them again.
    panels: list[Annotated[str, Field(max_length=300)]] | None = Field(default=None, max_length=12)
    # How those who speak sound in this shot, what is heard, and what the score does.
    voice_notes: str | None = Field(default=None, max_length=300)
    sound_notes: str | None = Field(default=None, max_length=300)
    music_notes: str | None = Field(default=None, max_length=300)
    # What the background and the ground show, and whether they must be right in this shot.
    setting_notes: str | None = Field(default=None, max_length=300)
    setting_matters: bool | None = None
    # Whatever else the clip has to get right.
    clip_notes: str | None = Field(default=None, max_length=300)


class StoryboardBody(VaultBody):
    # Only these shots; leave it out for every shot that has no frame yet.
    shot_ids: list[str] = Field(default_factory=list, max_length=500)
    # Draw the frames of ``shot_ids`` again although they are there.
    redraw: bool = False
    # Draw each shot as comic panels, which are planned first.
    comic: bool = False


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


class TimelineBody(BaseModel):
    # Every shot of the film in its new order. None at all brings the studio's own cut back.
    items: list[TimelineItem] = Field(default_factory=list, max_length=400)
    music: TimelineMusic = Field(default_factory=TimelineMusic)


class RepairBody(VaultBody):
    shot_id: str = Field(min_length=1, max_length=128)
    # What should be different, such as "make the lamp blue".
    instruction: str = Field(min_length=3, max_length=1000)


class LanguageBody(VaultBody):
    # Its code, such as "es".
    language: str = Field(pattern="^[a-z]{2}$")
    # Also have the narrator speak it, in masters of their own.
    dub: bool = False


class PublishingBody(VaultBody):
    # What should be different from the last suggestions, such as "funnier".
    wish: str = Field(default="", max_length=500)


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


@router.get("/v1/productions/{production_id}/timeline")
async def get_timeline(
    production_id: str,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Any:
    """The shots of the cut in order, with their takes and trims, and the music's level."""
    _read(x_api_key, authorization)
    return await proxy.get_internal(f"/internal/productions/{_safe(production_id)}/timeline")


@router.post("/v1/productions/{production_id}/timeline", status_code=202)
async def cut_again(
    production_id: str,
    body: TimelineBody,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Any:
    """Save the timeline and cut the film that way. Nothing is filmed, so it costs nothing."""
    _mutate(x_api_key, authorization)
    return await _forward(production_id, "timeline", body)


@router.post("/v1/productions/{production_id}/repair-shot")
async def repair_shot(
    production_id: str,
    body: RepairBody,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Any:
    """Change one thing in a shot's clip. Paid like filming its seconds; the clip before stays."""
    _mutate(x_api_key, authorization)
    return await _forward(production_id, "repair-shot", body, slow=True)


@router.post("/v1/productions/{production_id}/language")
async def make_language(
    production_id: str,
    body: LanguageBody,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Any:
    """Subtitles in another language and, if asked, the film with its narrator speaking it."""
    _mutate(x_api_key, authorization)
    return await _forward(production_id, "language", body, slow=True)


@router.post("/v1/productions/{production_id}/publishing")
async def suggest_publishing(
    production_id: str,
    body: PublishingBody,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Any:
    """Suggest titles, descriptions and hashtags for a finished film. Nothing is posted."""
    _mutate(x_api_key, authorization)
    return await _forward(production_id, "publishing", body, slow=True)


@router.get("/v1/productions/{production_id}/export/editors")
async def export_for_editors(
    production_id: str,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Response:
    """The cut as a timeline for Premiere Pro and DaVinci Resolve, with all its files."""
    _read(x_api_key, authorization)
    return await zip_answer(f"/internal/productions/{_safe(production_id)}/export/editors")

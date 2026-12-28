"""What to publish a finished film with: titles, descriptions and hashtags."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from ... import studio_publishing
from ...auth import AuthContext
from ...studio import activity
from ...studio.publishing import MAX_WISH_CHARS
from .._deps import MUTATION_AUTH_DEP
from ._jobs import NO_WAIT_DEP, run_step
from ._shared import ONE_MODE_DEP, answered, route_id, with_vault

router = APIRouter()


class PublishingRequest(BaseModel):
    # What should be different, such as "funnier".
    wish: str = Field(default="", max_length=MAX_WISH_CHARS)
    # Provider keys for this call only; never stored.
    vault: dict[str, str] = Field(default_factory=dict)


@router.post("/internal/productions/{production_id}/publishing", dependencies=[ONE_MODE_DEP])
async def suggest_publishing(
    request: Request,
    production_id: str,
    payload: PublishingRequest,
    no_wait: bool = NO_WAIT_DEP,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> Any:
    """Suggest titles, descriptions and hashtags for a finished film. Nothing is posted."""
    pid = route_id(production_id, "production_id")
    settings = request.app.state.settings
    wish = " ".join(payload.wish.split())

    async def suggest() -> dict[str, Any]:
        with activity.for_production(pid):
            return await with_vault(
                payload.vault, lambda: studio_publishing.suggest(settings, pid, wish)
            )

    asked = {"wish": wish} if wish else None
    return await answered(run_step(request, pid, "publishing", no_wait, suggest, asked))

"""A finished film in other languages: subtitles, and a dubbed narrator."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from ... import studio_translate
from ...auth import AuthContext
from ...studio import activity
from .._deps import MUTATION_AUTH_DEP
from ._jobs import NO_WAIT_DEP, run_step
from ._shared import ONE_MODE_DEP, answered, route_id, with_vault

router = APIRouter()


class LanguageRequest(BaseModel):
    # Its code, such as "es" (``studio/translate.py``).
    language: str = Field(pattern="^[a-z]{2}$")
    # Also have the narrator speak it, in masters of their own.
    dub: bool = False
    # Provider keys for this call only; never stored.
    vault: dict[str, str] = Field(default_factory=dict)


@router.post("/internal/productions/{production_id}/language", dependencies=[ONE_MODE_DEP])
async def make_language(
    request: Request,
    production_id: str,
    payload: LanguageRequest,
    no_wait: bool = NO_WAIT_DEP,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> Any:
    """Subtitles in another language and, if asked, the film with its narrator speaking it."""
    pid = route_id(production_id, "production_id")
    settings = request.app.state.settings

    async def make() -> dict[str, Any]:
        with activity.for_production(pid):
            return await with_vault(
                payload.vault,
                lambda: studio_translate.make_language(
                    settings, pid, payload.language, dub=payload.dub, vault=payload.vault
                ),
            )

    return await answered(run_step(request, pid, "language", no_wait, make))

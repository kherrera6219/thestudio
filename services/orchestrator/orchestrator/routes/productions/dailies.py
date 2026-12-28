"""An unfinished film: its draft, and the plan for the shots that are filmed again."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ... import render_client, studio_dailies, studio_fix_plan, studio_generation
from ...auth import AuthContext
from ...studio import production_records as pr
from .._deps import MUTATION_AUTH_DEP
from ._jobs import NO_WAIT_DEP, run_step
from ._shared import ONE_MODE_DEP, route_id

router = APIRouter()


class FixPlanRequest(BaseModel):
    vault: dict[str, str] = Field(
        default_factory=dict, description="per-request provider keys; never stored"
    )


@router.post("/internal/productions/{production_id}/draft", dependencies=[ONE_MODE_DEP])
async def make_draft(
    request: Request,
    production_id: str,
    no_wait: bool = NO_WAIT_DEP,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> Any:
    """Join the clips there are, rejected ones too, into one video to watch. Costs nothing."""
    pid = route_id(production_id, "production_id")
    try:
        client = render_client.default_client()
        return await run_step(
            request,
            pid,
            "draft",
            no_wait,
            lambda: studio_dailies.make_draft(request.app.state.settings, pid, client=client),
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
    except pr.ProductionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except render_client.RenderUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except render_client.RenderFailed as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/internal/productions/{production_id}/fix-plan", dependencies=[ONE_MODE_DEP])
async def get_fix_plan(
    request: Request,
    production_id: str,
    payload: FixPlanRequest,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """What carrying on films, why, and what it costs. Changes and pays nothing.

    A POST, because the price depends on the models the given keys open.
    """
    pid = route_id(production_id, "production_id")
    try:
        registry = studio_generation.registry_for(payload.vault)
    except studio_generation.ProviderMissing as exc:
        raise HTTPException(status_code=503, detail=str(exc).strip("'\"")) from exc
    try:
        return await studio_fix_plan.fix_plan(request.app.state.settings, pid, registry)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc

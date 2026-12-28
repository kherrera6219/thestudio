"""An unfinished film: its draft, and the plan for the shots that are filmed again."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header

from shared_runtime.api_answers import CheckedRoute

from .productions import VaultBody, _mutate, _post, _safe

router = APIRouter(tags=["productions"], route_class=CheckedRoute)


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

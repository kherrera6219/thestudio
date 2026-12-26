"""The activity log: who approved what, whether it is unchanged, and a signed copy of it."""

from __future__ import annotations

from typing import Any, Literal, cast

from fastapi import APIRouter, Header, Query, Response
from pydantic import BaseModel, Field

from shared_runtime.api_answers import CheckedRoute

from .. import auth, proxy

router = APIRouter(tags=["audit"], route_class=CheckedRoute)


class KeyChangeBody(BaseModel):
    """A change to a saved provider key, without the key."""

    slot_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._-]+$")
    provider: str = Field(default="", max_length=40, pattern=r"^[A-Za-z0-9._-]*$")
    model: str = Field(default="", max_length=80, pattern=r"^[A-Za-z0-9._-]*$")
    change: Literal["add", "replace", "delete", "choose_model"]
    stage: Literal["started", "finished", "failed"]


@router.get("/v1/audit")
async def list_audit_entries(
    production_id: str | None = Query(default=None, max_length=128),
    action: str | None = Query(default=None, max_length=60),
    before: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    """Entries, newest first; give ``next_before`` back as ``before`` for the next page."""
    auth.require_operator_access(x_api_key=x_api_key, authorization=authorization)
    given = {"production_id": production_id, "action": action, "before": before, "limit": limit}
    params = {name: value for name, value in given.items() if value is not None}
    return cast("dict[str, Any]", await proxy.get_internal("/internal/audit", params=params))


@router.get("/v1/audit/verify")
async def verify_audit_log(
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    """Whether the log is whole and unchanged, from the first entry to the last."""
    auth.require_operator_access(x_api_key=x_api_key, authorization=authorization)
    return cast("dict[str, Any]", await proxy.get_internal("/internal/audit/verify"))


@router.get("/v1/audit/export", response_class=Response)
async def export_audit_log(
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Response:
    """The whole log as a signed file; ``scripts/verify_audit_export.py`` checks it."""
    auth.require_operator_access(x_api_key=x_api_key, authorization=authorization)
    return cast("Response", await proxy.get_internal("/internal/audit/export"))


@router.post("/v1/audit/key-changes", status_code=201)
async def note_key_change(
    body: KeyChangeBody,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    """The console calls this before it changes a saved key, and again after."""
    auth.require_mutation_access(x_api_key=x_api_key, authorization=authorization)
    return cast(
        "dict[str, Any]",
        await proxy.post_internal("/internal/audit/key-changes", json_body=body.model_dump()),
    )

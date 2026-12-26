"""The activity log (``storage_audit.py``): read it, check it, export it, note key changes."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field

from .. import storage_audit
from ..auth import AuthContext
from ._deps import INTERNAL_AUTH_DEP, MUTATION_AUTH_DEP
from .productions._shared import call, route_id

router = APIRouter()


class KeyChange(BaseModel):
    """A change to a saved provider key. The key itself is never sent here."""

    slot_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._-]+$")
    provider: str = Field(default="", max_length=40, pattern=r"^[A-Za-z0-9._-]*$")
    model: str = Field(default="", max_length=80, pattern=r"^[A-Za-z0-9._-]*$")
    change: Literal["add", "replace", "delete", "choose_model"]
    # Written before the key file changes, and once more when that worked or failed.
    stage: Literal["started", "finished", "failed"]


@router.get("/internal/audit")
async def list_audit_entries(
    request: Request,
    production_id: str | None = Query(default=None, max_length=128),
    action: str | None = Query(default=None, max_length=60),
    before: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """Entries, newest first; give ``next_before`` back as ``before`` for the next page."""
    return await call(
        request,
        storage_audit.list_entries,
        production_id=route_id(production_id, "production_id") if production_id else None,
        action=action,
        before=before,
        limit=limit,
    )


@router.get("/internal/audit/verify")
async def verify_audit_log(request: Request, _: AuthContext = INTERNAL_AUTH_DEP) -> dict[str, Any]:
    """Whether the log is whole and unchanged, from the first entry to the last."""
    return await call(request, storage_audit.verify)


@router.get("/internal/audit/export")
async def export_audit_log(request: Request, _: AuthContext = INTERNAL_AUTH_DEP) -> Response:
    """The whole log as a signed file, for ``scripts/verify_audit_export.py``."""
    content = await call(request, storage_audit.export)
    return Response(
        content=content,
        media_type="application/x-ndjson",
        headers={"Content-Disposition": 'attachment; filename="thestudio-activity-log.jsonl"'},
    )


@router.post("/internal/audit/key-changes", status_code=201)
async def note_key_change(
    request: Request, payload: KeyChange, _: AuthContext = MUTATION_AUTH_DEP
) -> dict[str, Any]:
    """The console calls this before it changes a saved key, and again after."""
    detail = {
        "slot": payload.slot_id.upper(),
        "provider": payload.provider,
        "change": payload.change,
        **({"model": payload.model} if payload.model else {}),
    }
    entry = await call(request, storage_audit.record, f"key_change_{payload.stage}", detail=detail)
    return {"seq": entry["seq"]}

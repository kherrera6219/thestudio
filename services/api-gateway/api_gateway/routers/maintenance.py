"""Diagnostics, backup, restore and old event records. Only an administrator may use them."""

from __future__ import annotations

from typing import Any, cast

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, Field

from shared_runtime.api_answers import CheckedRoute

from .. import auth, proxy

router = APIRouter(tags=["maintenance"], route_class=CheckedRoute)


@router.post("/v1/maintenance/diagnostics")
async def create_gateway_diagnostics(
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    auth.require_admin_access(x_api_key=x_api_key, authorization=authorization)
    return cast(
        "dict[str, Any]",
        await proxy.post_internal("/internal/maintenance/diagnostics", timeout=30.0),
    )


class RestoreRequest(BaseModel):
    name: str = Field(max_length=100)


@router.get("/v1/maintenance/backups")
async def list_gateway_backups(
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    auth.require_admin_access(x_api_key=x_api_key, authorization=authorization)
    return cast("dict[str, Any]", await proxy.get_internal("/internal/maintenance/backups"))


@router.post("/v1/maintenance/backup", status_code=202)
async def trigger_gateway_backup(
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    auth.require_admin_access(x_api_key=x_api_key, authorization=authorization)
    return cast("dict[str, Any]", await proxy.post_internal("/internal/maintenance/backup"))


@router.post("/v1/maintenance/restore", status_code=202)
async def trigger_gateway_restore(
    payload: RestoreRequest,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    auth.require_admin_access(x_api_key=x_api_key, authorization=authorization)
    return cast(
        "dict[str, Any]",
        await proxy.post_internal(
            "/internal/maintenance/restore", json_body={"name": payload.name}
        ),
    )


@router.post("/v1/maintenance/prune-audit")
async def prune_old_events(
    retention_days: int | None = Query(default=None, ge=1, le=3650),
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    """Delete old event records. What people approved and decided is never deleted."""
    auth.require_admin_access(x_api_key=x_api_key, authorization=authorization)
    asked = "" if retention_days is None else f"?retention_days={retention_days}"
    return cast(
        "dict[str, Any]",
        await proxy.post_internal(f"/internal/maintenance/prune-audit{asked}", timeout=60.0),
    )


@router.post("/v1/maintenance/restore-test", status_code=202)
async def trigger_gateway_restore_test(
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    """Restore the newest backup into a database of its own, to prove that it works."""
    auth.require_admin_access(x_api_key=x_api_key, authorization=authorization)
    return cast("dict[str, Any]", await proxy.post_internal("/internal/maintenance/restore-test"))


@router.get("/v1/maintenance/upkeep")
async def get_gateway_upkeep(
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    """What the studio does by itself: backups, restore tests and clean-ups."""
    auth.require_admin_access(x_api_key=x_api_key, authorization=authorization)
    return cast("dict[str, Any]", await proxy.get_internal("/internal/maintenance/upkeep"))


class MediaCleanupRequest(BaseModel):
    enabled: bool
    days: int = Field(ge=1, le=3650)


@router.get("/v1/maintenance/media-cleanup")
async def preview_gateway_media_cleanup(
    days: int = Query(default=30, ge=1, le=3650),
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    """The files that the automatic clean-up of finished films would delete now."""
    auth.require_admin_access(x_api_key=x_api_key, authorization=authorization)
    return cast(
        "dict[str, Any]",
        await proxy.get_internal("/internal/maintenance/media-cleanup", params={"days": days}),
    )


@router.post("/v1/maintenance/media-cleanup")
async def choose_gateway_media_cleanup(
    payload: MediaCleanupRequest,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    """Switch the automatic clean-up of finished films on or off."""
    auth.require_admin_access(x_api_key=x_api_key, authorization=authorization)
    return cast(
        "dict[str, Any]",
        await proxy.post_internal(
            "/internal/maintenance/media-cleanup", json_body=payload.model_dump()
        ),
    )

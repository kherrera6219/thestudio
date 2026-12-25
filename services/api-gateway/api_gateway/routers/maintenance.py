"""Diagnostics, backup and restore. Only an administrator may use them."""

from __future__ import annotations

from typing import Any, cast

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field

from .. import auth, proxy

router = APIRouter(tags=["maintenance"])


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

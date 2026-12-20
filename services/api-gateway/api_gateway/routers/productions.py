"""Productions router: what the console's player needs (build-out PR 7).

Read routes need operator access, the screening decision needs mutation
access. Everything is forwarded to the orchestrator's ``/internal/productions``
routes with the internal service key; the browser never sees that key.
"""

from __future__ import annotations

import os
from typing import Any

import httpx
from fastapi import APIRouter, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field


class ReviewBody(BaseModel):
    decision: str = Field(pattern="^(approve|changes)$")
    notes: str = Field(default="", max_length=4000)
    master_asset_id: str | None = Field(default=None, max_length=128)


def build_productions_router() -> APIRouter:
    import sys

    gateway_main = sys.modules["api_gateway.main"]

    router = APIRouter(tags=["productions"])

    @router.get("/v1/productions")
    async def list_productions(
        status: str | None = Query(default=None, max_length=32),
        limit: int = Query(default=50, ge=1, le=200),
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        gateway_main._require_operator_access(x_api_key=x_api_key, authorization=authorization)
        params: dict[str, Any] = {"limit": limit}
        if status:
            params["status"] = status
        return await gateway_main._proxy_get_internal("/internal/productions", params=params)

    @router.get("/v1/productions/{production_id}")
    async def get_production(
        production_id: str,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        gateway_main._require_operator_access(x_api_key=x_api_key, authorization=authorization)
        return await gateway_main._proxy_get_internal(f"/internal/productions/{_safe(production_id)}")

    @router.get("/v1/productions/{production_id}/masters")
    async def get_masters(
        production_id: str,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        gateway_main._require_operator_access(x_api_key=x_api_key, authorization=authorization)
        return await gateway_main._proxy_get_internal(
            f"/internal/productions/{_safe(production_id)}/masters"
        )

    @router.get("/v1/productions/{production_id}/masters/{asset_id}/provenance")
    async def get_master_provenance(
        production_id: str,
        asset_id: str,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        gateway_main._require_operator_access(x_api_key=x_api_key, authorization=authorization)
        return await gateway_main._proxy_get_internal(
            f"/internal/productions/{_safe(production_id)}/masters/{_safe(asset_id)}/provenance"
        )

    @router.get("/v1/productions/{production_id}/assets/{asset_id}/content")
    async def get_asset_content(
        production_id: str,
        asset_id: str,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Response:
        gateway_main._require_operator_access(x_api_key=x_api_key, authorization=authorization)
        path = f"/internal/productions/{_safe(production_id)}/assets/{_safe(asset_id)}/content"
        internal_key = gateway_main._require_internal_service_api_key()
        timeout = max(5.0, float(os.getenv("GATEWAY_MEDIA_TIMEOUT_SECONDS", "120") or 120))
        try:
            async with gateway_main._create_internal_client(timeout=timeout) as client:
                upstream = await client.get(
                    f"{gateway_main.ORCHESTRATOR_URL}{path}", headers={"x-api-key": internal_key}
                )
        except httpx.RequestError as exc:
            raise HTTPException(status_code=502, detail="orchestrator unavailable") from exc
        if upstream.status_code == 404:
            raise HTTPException(status_code=404, detail="asset not found")
        if upstream.status_code >= 400:
            raise HTTPException(status_code=502, detail="asset could not be loaded")
        return Response(
            content=upstream.content,
            media_type=upstream.headers.get("content-type", "application/octet-stream"),
            headers={"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"},
        )

    @router.post("/v1/productions/{production_id}/review")
    async def review(
        production_id: str,
        body: ReviewBody,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        gateway_main._require_mutation_access(x_api_key=x_api_key, authorization=authorization)
        return await gateway_main._proxy_post_internal(
            f"/internal/productions/{_safe(production_id)}/review",
            json_body={**body.model_dump(), "reviewer": "operator"},
        )

    return router


def _safe(value: str) -> str:
    """Path ids are letters, digits, dashes and underscores only."""
    text = str(value or "")
    if not text or len(text) > 128 or not all(ch.isalnum() or ch in "-_" for ch in text):
        raise HTTPException(status_code=400, detail="invalid id")
    return text

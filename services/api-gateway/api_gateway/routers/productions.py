"""Productions router: what the console's player needs (build-out PR 7).

Read routes need operator access, the screening decision needs mutation
access. Everything is forwarded to the orchestrator's ``/internal/productions``
routes with the internal service key; the browser never sees that key.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from typing import Any

import httpx
from fastapi import APIRouter, Header, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from shared_runtime.api_answers import CheckedRoute

from .. import auth, caller, proxy, settings


class CreateBody(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    tier: str = Field(default="short", max_length=40)
    brief: dict[str, Any] = Field(default_factory=dict)


class VaultBody(BaseModel):
    # Provider keys the console adds from its vault for this call only; the
    # orchestrator never stores them.
    vault: dict[str, str] = Field(default_factory=dict)


class ProduceBody(VaultBody):
    # References to make again before the shoot, such as "character:pip".
    redo_references: list[str] = Field(default_factory=list, max_length=50)
    # References to film without, after they could not be made.
    film_without: list[str] = Field(default_factory=list, max_length=50)


class StopBody(BaseModel):
    # Also give up on clips that were already sent: they count at their estimate and are lost.
    now: bool = False


class ChangePlanBody(VaultBody):
    # One more note, for a cut that is already back in production.
    notes: str = Field(default="", max_length=4000)


class ApplyChangesBody(VaultBody):
    plan_id: str = Field(min_length=1, max_length=128)
    # The changes to make; leave it out for all of them, or send none to keep the cut as it is.
    items: list[str] | None = Field(default=None, max_length=100)


class ProducerBody(VaultBody):
    message: str = Field(min_length=1, max_length=4000)
    history: list[dict[str, Any]] = Field(default_factory=list, max_length=40)
    answers: dict[str, str] = Field(default_factory=dict, max_length=20)


class LockBody(BaseModel):
    cost_cap_usd: float = Field(ge=0)
    rights_override_note: str | None = Field(default=None, max_length=2000)


class CapBody(BaseModel):
    cost_cap_usd: float = Field(gt=0)


class BenchmarkBody(VaultBody):
    label: str = Field(default="", max_length=120)


# Model-backed steps can take minutes.
_SLOW_S = float(os.getenv("GATEWAY_STUDIO_TIMEOUT_SECONDS", "600") or 600)


class ActReviewBody(BaseModel):
    decision: str = Field(pattern="^(approve|changes)$")
    notes: str = Field(default="", max_length=4000)


class CleanupBody(BaseModel):
    # Preview unless the operator turns this off: deleting media cannot be undone.
    dry_run: bool = True


class ReviewBody(BaseModel):
    decision: str = Field(pattern="^(approve|changes)$")
    notes: str = Field(default="", max_length=4000)
    master_asset_id: str | None = Field(default=None, max_length=128)


def build_productions_router() -> APIRouter:
    router = APIRouter(tags=["productions"], route_class=CheckedRoute)

    @router.get("/v1/productions")
    async def list_productions(
        status: str | None = Query(default=None, max_length=100),
        q: str = Query(default="", max_length=200),
        trash: bool = Query(default=False),
        summary: bool = Query(default=False),
        cursor: str | None = Query(default=None, max_length=400),
        limit: int = Query(default=50, ge=1, le=200),
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        """A page, newest activity first; ``next_cursor`` given back as ``cursor`` is the next."""
        auth.require_operator_access(x_api_key=x_api_key, authorization=authorization)
        params: dict[str, Any] = {"limit": limit}
        for key, value in (("status", status), ("q", q), ("cursor", cursor)):
            if value:
                params[key] = value
        for key, on in (("trash", trash), ("summary", summary)):
            if on:
                params[key] = "true"
        return await proxy.get_internal("/internal/productions", params=params)

    @router.get("/v1/productions/{production_id}")
    async def get_production(
        production_id: str,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        auth.require_operator_access(x_api_key=x_api_key, authorization=authorization)
        return await proxy.get_internal(f"/internal/productions/{_safe(production_id)}")

    @router.delete("/v1/productions/{production_id}")
    async def trash_production(
        production_id: str,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        """Into the trash; ``restore`` takes it out again until its days are over."""
        _mutate(x_api_key, authorization)
        return await _post(f"/internal/productions/{_safe(production_id)}/trash", {})

    @router.post("/v1/productions/{production_id}/restore")
    async def restore_production(
        production_id: str,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _mutate(x_api_key, authorization)
        return await _post(f"/internal/productions/{_safe(production_id)}/restore", {})

    @router.post("/v1/productions/{production_id}/delete-for-good")
    async def delete_production_for_good(
        production_id: str,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        """Only for one that is in the trash. This cannot be undone."""
        _mutate(x_api_key, authorization)
        return await _post(f"/internal/productions/{_safe(production_id)}/delete-for-good", {})

    @router.get("/v1/productions/{production_id}/export")
    async def export_production(
        production_id: str,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Response:
        """The film with its script, records and costs as one zip, made while it is sent."""
        _read(x_api_key, authorization)
        upstream, body = await _stream(
            f"/internal/productions/{_safe(production_id)}/export",
            missing="production not found",
            failed="the export could not be made",
        )
        return StreamingResponse(
            body,
            media_type="application/zip",
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Disposition": upstream.headers.get("content-disposition", "attachment"),
            },
        )

    @router.get("/v1/productions/{production_id}/masters")
    async def get_masters(
        production_id: str,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        auth.require_operator_access(x_api_key=x_api_key, authorization=authorization)
        return await proxy.get_internal(f"/internal/productions/{_safe(production_id)}/masters")

    @router.get("/v1/productions/{production_id}/masters/{asset_id}/provenance")
    async def get_master_provenance(
        production_id: str,
        asset_id: str,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        auth.require_operator_access(x_api_key=x_api_key, authorization=authorization)
        return await proxy.get_internal(
            f"/internal/productions/{_safe(production_id)}/masters/{_safe(asset_id)}/provenance"
        )

    @router.get("/v1/productions/{production_id}/assets/{asset_id}/content")
    async def get_asset_content(
        production_id: str,
        asset_id: str,
        byte_range: str | None = Header(default=None, alias="Range"),
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Response:
        auth.require_operator_access(x_api_key=x_api_key, authorization=authorization)
        path = f"/internal/productions/{_safe(production_id)}/assets/{_safe(asset_id)}/content"
        upstream, body = await _stream(
            path,
            {"Range": byte_range} if byte_range else {},
            missing="asset not found",
            failed="asset could not be loaded",
        )
        headers = {
            "Accept-Ranges": "bytes",
            "Cache-Control": "private, max-age=300",
            "X-Content-Type-Options": "nosniff",
        }
        for name in ("Content-Length", "Content-Range"):
            if value := upstream.headers.get(name):
                headers[name] = value
        return StreamingResponse(
            body,
            status_code=upstream.status_code,
            media_type=upstream.headers.get("content-type", "application/octet-stream"),
            headers=headers,
        )

    @router.post("/v1/productions/{production_id}/review")
    async def review(
        production_id: str,
        body: ReviewBody,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        auth.require_mutation_access(x_api_key=x_api_key, authorization=authorization)
        return await proxy.post_internal(
            f"/internal/productions/{_safe(production_id)}/review",
            json_body=body.model_dump(),
        )

    async def _post(path: str, body: dict[str, Any], *, slow: bool = False) -> Any:
        return await proxy.post_internal(path, json_body=body, timeout=_SLOW_S if slow else 30.0)

    def _mutate(x_api_key: str | None, authorization: str | None) -> None:
        auth.require_mutation_access(x_api_key=x_api_key, authorization=authorization)

    def _read(x_api_key: str | None, authorization: str | None) -> None:
        auth.require_operator_access(x_api_key=x_api_key, authorization=authorization)

    @router.post("/v1/productions", status_code=201)
    async def create_production(
        body: CreateBody,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _mutate(x_api_key, authorization)
        return await _post("/internal/productions", body.model_dump())

    @router.post("/v1/productions/{production_id}/producer")
    async def producer(
        production_id: str,
        body: ProducerBody,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _mutate(x_api_key, authorization)
        return await _post(
            f"/internal/productions/{_safe(production_id)}/producer", body.model_dump(), slow=True
        )

    @router.post("/v1/productions/{production_id}/rights-review")
    async def rights_review(
        production_id: str,
        body: VaultBody,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _mutate(x_api_key, authorization)
        return await _post(
            f"/internal/productions/{_safe(production_id)}/rights-review",
            body.model_dump(),
            slow=True,
        )

    @router.post("/v1/productions/{production_id}/lock-brief")
    async def lock_brief(
        production_id: str,
        body: LockBody,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _mutate(x_api_key, authorization)
        return await _post(
            f"/internal/productions/{_safe(production_id)}/lock-brief",
            body.model_dump(exclude_none=True),
        )

    @router.post("/v1/productions/{production_id}/script")
    async def script(
        production_id: str,
        body: VaultBody,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _mutate(x_api_key, authorization)
        return await _post(
            f"/internal/productions/{_safe(production_id)}/script", body.model_dump(), slow=True
        )

    @router.post("/v1/productions/{production_id}/approve-estimate")
    async def approve_estimate(
        production_id: str,
        body: CapBody,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _mutate(x_api_key, authorization)
        return await _post(
            f"/internal/productions/{_safe(production_id)}/approve-estimate",
            body.model_dump(),
        )

    @router.get("/v1/productions/{production_id}/changes")
    async def get_changes(
        production_id: str,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _read(x_api_key, authorization)
        return await proxy.get_internal(f"/internal/productions/{_safe(production_id)}/changes")

    @router.post("/v1/productions/{production_id}/changes")
    async def plan_changes(
        production_id: str,
        body: ChangePlanBody,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _mutate(x_api_key, authorization)
        return await _post(
            f"/internal/productions/{_safe(production_id)}/changes", body.model_dump(), slow=True
        )

    @router.post("/v1/productions/{production_id}/apply-changes", status_code=202)
    async def apply_changes(
        production_id: str,
        body: ApplyChangesBody,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _mutate(x_api_key, authorization)
        return await _post(
            f"/internal/productions/{_safe(production_id)}/apply-changes", body.model_dump()
        )

    @router.post("/v1/productions/{production_id}/produce", status_code=202)
    async def produce(
        production_id: str,
        body: ProduceBody,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _mutate(x_api_key, authorization)
        return await _post(
            f"/internal/productions/{_safe(production_id)}/produce",
            {**body.model_dump(), "wait": False},
        )

    @router.post("/v1/productions/{production_id}/stop")
    async def stop(
        production_id: str,
        body: StopBody,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        """Start nothing new on this production; what was already sent is still kept."""
        _mutate(x_api_key, authorization)
        return await _post(f"/internal/productions/{_safe(production_id)}/stop", body.model_dump())

    @router.get("/v1/productions/{production_id}/produce")
    async def produce_status(
        production_id: str,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _read(x_api_key, authorization)
        return await proxy.get_internal(f"/internal/productions/{_safe(production_id)}/produce")

    @router.get("/v1/productions/{production_id}/assets")
    async def assets(
        production_id: str,
        kind: str | None = Query(default=None, max_length=20),
        limit: int | None = Query(default=None, ge=1, le=1000),
        cursor: str | None = Query(default=None, max_length=400),
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _read(x_api_key, authorization)
        given = {"kind": kind, "limit": limit, "cursor": cursor}
        params = {key: value for key, value in given.items() if value} or None
        return await proxy.get_internal(
            f"/internal/productions/{_safe(production_id)}/assets", params=params
        )

    @router.get("/v1/studio/spend")
    async def spend(
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _read(x_api_key, authorization)
        return await proxy.get_internal("/internal/studio/spend")

    @router.get("/v1/studio/providers")
    async def providers(
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _read(x_api_key, authorization)
        return await proxy.get_internal("/internal/studio/providers")

    @router.get("/v1/studio/benchmark")
    async def benchmark_runs(
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _read(x_api_key, authorization)
        return await proxy.get_internal("/internal/studio/benchmark")

    @router.post("/v1/studio/benchmark")
    async def run_benchmark(
        body: BenchmarkBody,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _mutate(x_api_key, authorization)
        return await _post("/internal/studio/benchmark", body.model_dump(), slow=True)

    @router.post("/v1/studio/benchmark/stop")
    async def stop_benchmark(
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        """Make no more calls for the benchmark that runs. It is not scored."""
        _mutate(x_api_key, authorization)
        return await _post("/internal/studio/benchmark/stop", {})

    @router.get("/v1/productions/{production_id}/acts")
    async def acts(
        production_id: str,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _read(x_api_key, authorization)
        return await proxy.get_internal(f"/internal/productions/{_safe(production_id)}/acts")

    @router.post("/v1/productions/{production_id}/acts/{act}/review")
    async def review_act(
        production_id: str,
        act: int,
        body: ActReviewBody,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _mutate(x_api_key, authorization)
        if act < 1 or act > 20:
            raise HTTPException(status_code=422, detail="act must be between 1 and 20")
        return await _post(
            f"/internal/productions/{_safe(production_id)}/acts/{act}/review",
            body.model_dump(),
        )

    @router.post("/v1/productions/{production_id}/cleanup")
    async def cleanup(
        production_id: str,
        body: CleanupBody,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _mutate(x_api_key, authorization)
        return await _post(
            f"/internal/productions/{_safe(production_id)}/cleanup", body.model_dump(), slow=True
        )

    @router.get("/v1/productions/{production_id}/bible")
    async def bible(
        production_id: str,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _read(x_api_key, authorization)
        return await proxy.get_internal(f"/internal/productions/{_safe(production_id)}/bible")

    @router.get("/v1/productions/{production_id}/status-sheet")
    async def status_sheet(
        production_id: str,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _read(x_api_key, authorization)
        return await proxy.get_internal(
            f"/internal/productions/{_safe(production_id)}/status-sheet"
        )

    @router.get("/v1/productions/{production_id}/creative-record")
    async def creative_record(
        production_id: str,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _read(x_api_key, authorization)
        return await proxy.get_internal(
            f"/internal/productions/{_safe(production_id)}/creative-record"
        )

    @router.get("/v1/studio/references")
    async def references(
        q: str = Query(default="", max_length=300),
        series: str = Query(default="", max_length=120),
        kind: str = Query(default="", pattern="^(|character|location)$"),
        limit: int = Query(default=20, ge=1, le=50),
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        _read(x_api_key, authorization)
        params: dict[str, Any] = {"limit": limit}
        for key, value in (("q", q), ("series", series), ("kind", kind)):
            if value:
                params[key] = value
        return await proxy.get_internal("/internal/studio/references", params=params)

    return router


async def _stream(
    path: str, headers: dict[str, str] | None = None, *, missing: str, failed: str
) -> tuple[httpx.Response, AsyncIterator[bytes]]:
    """Ask the orchestrator for a file. It is passed on as it arrives, never held in memory.

    ``missing`` and ``failed`` are what the caller reads when there is none.
    """
    asked = {
        "x-api-key": proxy.require_internal_service_api_key(),
        **caller.headers(),
        **(headers or {}),
    }
    timeout = max(5.0, float(os.getenv("GATEWAY_MEDIA_TIMEOUT_SECONDS", "120") or 120))
    client = proxy.create_internal_client(timeout=timeout)
    try:
        upstream = await client.send(
            client.build_request("GET", f"{settings.ORCHESTRATOR_URL}{path}", headers=asked),
            stream=True,
        )
    except httpx.RequestError as exc:
        await client.aclose()
        raise proxy.unreachable() from exc

    status = upstream.status_code
    if status >= 400 and status != 416:
        try:
            if status in (404, 409, 410, 503):
                await upstream.aread()
        finally:
            await upstream.aclose()
            await client.aclose()
        if status == 503:
            raise proxy.passed_on_503(upstream)
        if status == 404:
            raise proxy.refusal(upstream, 404, missing, detail=missing)
        if status in (409, 410):
            raise proxy.refusal(upstream, status, failed)
        raise HTTPException(status_code=502, detail=failed)

    async def body() -> AsyncIterator[bytes]:
        try:
            async for chunk in upstream.aiter_bytes():
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    return upstream, body()


def _safe(value: str) -> str:
    """Path ids are letters, digits, dashes and underscores only."""
    text = str(value or "")
    if not text or len(text) > 128 or not all(ch.isalnum() or ch in "-_" for ch in text):
        raise HTTPException(status_code=400, detail="invalid id")
    return text

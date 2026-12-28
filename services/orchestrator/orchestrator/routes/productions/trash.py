"""The trash, deleting for good, and taking a whole production out as a file."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from shared_runtime.api_error_answers import ApiProblem

from ... import object_store, studio_deletion, studio_editor_export, studio_export, work_pools
from ...auth import AuthContext
from .._deps import INTERNAL_AUTH_DEP, MUTATION_AUTH_DEP
from ._shared import answered, call, route_id

LOGGER = logging.getLogger(__name__)

router = APIRouter()
# Routes that work on a production; the ones above are for the trash itself.
export = APIRouter()


async def _say_where_it_is(request: Request) -> AsyncIterator[None]:
    try:
        yield
    except HTTPException as exc:
        raw = request.path_params.get("production_id")
        if exc.status_code != 404 or raw is None:
            raise
        gone = await call(request, studio_deletion.why_gone, route_id(raw, "production_id"))
        if gone:
            raise HTTPException(status_code=410, detail=gone) from exc
        raise


# On every route of one production. Nothing finds one that was deleted, and instead of a bare
# "not found" the answer says that it is in the trash, or gone for good.
DELETED_DEP = Depends(_say_where_it_is)


@router.post("/internal/productions/{production_id}/trash")
async def trash_production(
    request: Request, production_id: str, _: AuthContext = MUTATION_AUTH_DEP
) -> dict[str, Any]:
    """Put a production in the trash. 409 while the studio works on it."""
    return await call(
        request, studio_deletion.move_to_trash, route_id(production_id, "production_id")
    )


@router.post("/internal/productions/{production_id}/restore")
async def restore_production(
    request: Request, production_id: str, _: AuthContext = MUTATION_AUTH_DEP
) -> dict[str, Any]:
    """Take a production out of the trash, as it was."""
    return await call(request, studio_deletion.take_back, route_id(production_id, "production_id"))


@router.post("/internal/productions/{production_id}/delete-for-good")
async def delete_production_for_good(
    request: Request, production_id: str, _: AuthContext = MUTATION_AUTH_DEP
) -> dict[str, Any]:
    """Remove a production that is in the trash. Its files go in the background."""
    pid = route_id(production_id, "production_id")
    deleted = await call(request, studio_deletion.delete_for_good, pid)
    # If this process ends first, ``purge_expired`` deletes the rest.
    app = request.app
    task = asyncio.create_task(
        work_pools.media(studio_deletion.clear_all_files, app.state.settings, pid)
    )
    tasks = getattr(app.state, "deletion_tasks", None)
    if tasks is None:
        tasks = app.state.deletion_tasks = set()
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return deleted


@export.get("/internal/productions/{production_id}/export")
async def export_production(
    request: Request, production_id: str, _: AuthContext = INTERNAL_AUTH_DEP
) -> StreamingResponse:
    """The film, its script, records and costs as one zip, made while it is sent."""
    pid = route_id(production_id, "production_id")
    made = await call(request, studio_export.prepare, pid)
    return await _as_zip(request, made)


@export.get("/internal/productions/{production_id}/export/editors")
async def export_for_editors(
    request: Request, production_id: str, _: AuthContext = INTERNAL_AUTH_DEP
) -> StreamingResponse:
    """The cut as a timeline for Premiere Pro and DaVinci Resolve, with all its files."""
    pid = route_id(production_id, "production_id")
    settings = request.app.state.settings
    made = await answered(studio_editor_export.prepare(settings, pid))
    return await _as_zip(request, made)


async def _as_zip(request: Request, made: studio_export.Export) -> StreamingResponse:
    settings = request.app.state.settings
    if made.media and not await work_pools.media(object_store.object_storage_ready, settings):
        raise ApiProblem(503, "object storage unavailable", code="media_store_unavailable")
    name = f"{made.folder}.zip"
    plain = name.encode("ascii", "ignore").decode().strip(". ") or "production.zip"
    return StreamingResponse(
        studio_export.write_zip(settings, made),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{plain}"; '
            f"filename*=UTF-8''{quote(name)}",
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )

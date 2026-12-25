"""What every production route needs: ids, storage calls and the caller's keys."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import HTTPException, Request

from ... import (
    studio_generation,
)
from ...studio import production_records as pr


def route_id(raw: str, label: str) -> str:
    try:
        return pr.clean_id(raw, label)
    except pr.ProductionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


async def call[T](request: Request, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run a storage call off the event loop and map rule errors to HTTP answers."""
    import orchestrator.main as _main

    app = request.app
    await _main._ensure_db_ready(app)
    try:
        return await asyncio.to_thread(fn, app.state.settings, *args, **kwargs)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
    except pr.ProductionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


async def with_vault[T](vault: dict[str, str], coro_fn: Callable[[], Awaitable[T]]) -> T:
    """Make the caller's provider keys visible to this request's model calls only."""
    return await studio_generation.with_vault(vault, coro_fn)

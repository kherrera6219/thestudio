"""What every production route needs: ids, storage calls and the caller's keys."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Depends, HTTPException, Request

from ... import readiness, sample_mode, studio_generation
from ... import storage_productions as sp
from ...auth import AuthContext
from ...storage_paging import BadCursor
from ...studio import production_records as pr
from .._deps import MUTATION_AUTH_DEP


def route_id(raw: str, label: str) -> str:
    try:
        return pr.clean_id(raw, label)
    except pr.ProductionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


async def call[T](request: Request, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run a storage call off the event loop and map rule errors to HTTP answers."""
    app = request.app
    await readiness.ensure_db_ready(app)
    try:
        return await asyncio.to_thread(fn, app.state.settings, *args, **kwargs)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
    except BadCursor as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except pr.ProductionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


async def answered[T](work: Awaitable[T]) -> T:
    """The rule errors of a step as HTTP answers."""
    try:
        return await work
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
    except pr.ProductionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


async def with_vault[T](vault: dict[str, str], coro_fn: Callable[[], Awaitable[T]]) -> T:
    """Make the caller's provider keys visible to this request's model calls only."""
    return await studio_generation.with_vault(vault, coro_fn)


async def _one_mode(
    request: Request, production_id: str, _: AuthContext = MUTATION_AUTH_DEP
) -> None:
    production = await call(request, sp.get_production, route_id(production_id, "production_id"))
    if production is not None:  # else the route itself answers 404
        check_mode(production)


def check_mode(production: dict[str, Any]) -> None:
    """409 when a sample production would get real work, or a real one sample work."""
    try:
        sample_mode.check_same_mode(sample_mode.is_sample(production.get("metadata")))
    except sample_mode.MixedModes as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# On every route that asks a model for something: a sample film never gets real work, nor a
# real production sample work. ``storage_spend`` refuses it too, for each single job.
ONE_MODE_DEP = Depends(_one_mode)

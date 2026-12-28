"""Single generations and storyboard frames."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ... import storage_productions as sp
from ... import (
    storage_spend,
    studio_generation,
    studio_jobs,
    studio_storage,
)
from ...auth import AuthContext
from ...spend_settling import finish
from ...studio import activity
from ...studio import production_records as pr
from ...studio import shoot as plan_rules
from ...studio.media_providers import MediaKind, MediaRequest, ProviderError
from .._deps import INTERNAL_AUTH_DEP, MUTATION_AUTH_DEP
from ._jobs import NO_WAIT_DEP, refuse_when_closing, run_step
from ._shared import ONE_MODE_DEP, call, route_id

router = APIRouter()


class GenerateRequest(BaseModel):
    kind: str = Field(pattern="^(image|video|voice|music)$")
    prompt: str = Field(min_length=1, max_length=4000)
    duration_s: float | None = Field(default=None, gt=0, le=600)
    aspect_ratio: str | None = Field(default=None, max_length=8)
    shot_id: str | None = Field(default=None, max_length=128)
    role: str = Field(default="clip", max_length=40)
    voice: str | None = Field(default=None, max_length=40)
    resolution: str | None = Field(default=None, pattern="^(720p|1080p|4k)$")
    # Provider keys for this call only; never stored.
    vault: dict[str, str] = Field(default_factory=dict)


class StoryboardRequest(BaseModel):
    limit: int = Field(default=50, ge=1, le=500)
    # Only these shots; leave it out for every shot that has no frame yet.
    shot_ids: list[str] = Field(default_factory=list, max_length=500)
    # Draw the frames of ``shot_ids`` again although they are there.
    redraw: bool = False
    vault: dict[str, str] = Field(default_factory=dict)


GENERATING_STATUSES = frozenset({"brief_locked", "in_production", "in_review"})


def _generation_guard(production: dict[str, Any] | None) -> dict[str, Any]:
    if production is None:
        raise HTTPException(status_code=404, detail="production not found")
    if production["status"] not in GENERATING_STATUSES:
        raise HTTPException(status_code=409, detail="nothing is generated before the brief locks")
    if (production.get("metadata") or {}).get("cost_hold"):
        raise HTTPException(
            status_code=409, detail="the shot-list estimate passes the cap; approve it first"
        )
    return production


@contextmanager
def refused_as_http() -> Iterator[None]:
    """What can go wrong with one paid job, as HTTP answers."""
    try:
        yield
    except storage_spend.SpendRefused as exc:
        raise HTTPException(
            status_code=409, detail={"status": "over_cap", "scope": exc.scope, "message": str(exc)}
        ) from exc
    except studio_generation.GenerationBlocked as exc:
        raise HTTPException(
            status_code=409,
            detail={"status": "rights_blocked", "rights_review": exc.review.to_dict()},
        ) from exc
    except studio_generation.GenerationEscalated as exc:
        raise HTTPException(
            status_code=422,
            detail={"status": "escalated", "refusals": exc.reasons, "prompts": exc.prompts},
        ) from exc
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except studio_jobs.StorageUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"object storage: {exc}") from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
    except pr.ProductionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


async def _generate_and_record(
    request: Request,
    production: dict[str, Any],
    media: MediaRequest,
    vault: dict[str, str],
    *,
    role: str,
    shot_id: str | None,
) -> dict[str, Any]:
    """Review, generate, store and record one asset; map failures to HTTP answers."""
    pid = production["production_id"]
    try:
        registry = studio_generation.registry_for(vault)
    except LookupError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    with refused_as_http():
        return await studio_jobs.run_job(
            request.app.state.settings, registry, pid, media, vault, role=role, shot_id=shot_id
        )


@router.get("/internal/studio/providers")
async def get_media_providers(_: AuthContext = INTERNAL_AUTH_DEP) -> dict[str, Any]:
    """The configured media provider, its models, prices, terms and the media storage policy."""
    return {
        **studio_generation.providers_snapshot(),
        "storage_policy": studio_storage.policy().to_dict(),
    }


@router.post(
    "/internal/productions/{production_id}/generate", status_code=201, dependencies=[ONE_MODE_DEP]
)
async def generate_asset(
    request: Request,
    production_id: str,
    payload: GenerateRequest,
    no_wait: bool = NO_WAIT_DEP,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> Any:
    """Generate one image, clip, voice line or music cue and record it as an asset.

    Several may be made at once, unless they are made in the background.
    """
    pid = route_id(production_id, "production_id")
    shot_id = route_id(payload.shot_id, "shot_id") if payload.shot_id else None
    production = _generation_guard(await call(request, sp.get_production, pid))
    refuse_when_closing(request.app)
    options: dict[str, Any] = {}
    if payload.voice:
        options["voice"] = payload.voice
    if payload.resolution:
        options["resolution"] = payload.resolution
    media = MediaRequest(
        kind=MediaKind(payload.kind),
        prompt=payload.prompt,
        duration_s=payload.duration_s,
        aspect_ratio=payload.aspect_ratio,
        options=options,
    )

    async def generate() -> dict[str, Any]:
        return await _generate_and_record(
            request, production, media, payload.vault, role=payload.role, shot_id=shot_id
        )

    if no_wait:
        return await run_step(request, pid, "generate", True, generate)
    return await generate()


@router.post(
    "/internal/productions/{production_id}/storyboard/generate", dependencies=[ONE_MODE_DEP]
)
async def generate_storyboard(
    request: Request,
    production_id: str,
    payload: StoryboardRequest,
    no_wait: bool = NO_WAIT_DEP,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> Any:
    """Generate the planned storyboard frames from the approved script, one image each."""
    pid = route_id(production_id, "production_id")
    production = _generation_guard(await call(request, sp.get_production, pid))
    script = dict((production.get("metadata") or {}).get("script") or {})
    frames = [dict(f) for f in script.get("storyboard") or [] if isinstance(f, dict)]
    if not frames:
        raise HTTPException(status_code=409, detail="write the script before the storyboard")
    if payload.redraw and not payload.shot_ids:
        raise HTTPException(status_code=400, detail="say which shots to draw again")
    if set(payload.shot_ids) - {str(f.get("shot_id")) for f in frames}:
        raise HTTPException(status_code=404, detail="shot not found in this production")
    return await run_step(
        request,
        pid,
        "storyboard",
        no_wait,
        lambda: _draw_storyboard(request, production, payload, script, frames),
    )


async def _draw_storyboard(
    request: Request,
    production: dict[str, Any],
    payload: StoryboardRequest,
    script: dict[str, Any],
    frames: list[dict[str, Any]],
) -> dict[str, Any]:
    pid = production["production_id"]
    aspect = plan_rules.aspect_ratio(production)
    failures: list[dict[str, Any]] = []
    made = 0
    with activity.for_production(pid), activity.saying("drawing the storyboard"):
        try:
            await _make_storyboard_frames(request, production, payload, frames, aspect, failures)
        finally:  # a run that was stopped keeps its frames too
            made = sum(1 for f in frames if f.pop("_made_now", False))
            script["storyboard"] = frames
            await finish(
                sp.update_production,
                request.app.state.settings,
                pid,
                metadata={"script": script},
            )
    return {
        "production_id": pid,
        "generated": made,
        "failed": failures,
        "remaining": sum(1 for f in frames if f.get("status") != "generated"),
        "storyboard": frames,
    }


async def _make_storyboard_frames(
    request: Request,
    production: dict[str, Any],
    payload: StoryboardRequest,
    frames: list[dict[str, Any]],
    aspect: str,
    failures: list[dict[str, Any]],
) -> None:
    """Generate up to ``payload.limit`` missing frames; marks each frame made now.

    Frames that failed in an earlier call are tried again.
    """
    made = 0
    chosen = set(payload.shot_ids)
    for frame in frames:
        if chosen and str(frame["shot_id"]) not in chosen:
            continue
        if frame.get("status") == "generated" and not payload.redraw:
            continue
        if made >= payload.limit:
            break
        media = MediaRequest(kind=MediaKind.IMAGE, prompt=str(frame["prompt"]), aspect_ratio=aspect)
        try:
            asset = await _generate_and_record(
                request,
                production,
                media,
                payload.vault,
                role="storyboard",
                shot_id=str(frame["shot_id"]),
            )
        except HTTPException as exc:
            if frame.get("status") != "generated":  # one that is drawn again stays as it was
                frame["status"] = "failed"
            frame["error"] = exc.detail
            failures.append({"shot_id": frame["shot_id"], "status": exc.status_code})
            blocked = isinstance(exc.detail, dict) and exc.detail.get("status") != "over_cap"
            if exc.status_code in {409, 502, 503} and not blocked:
                break  # budget, provider or storage trouble: stop the run
            continue
        frame.pop("error", None)
        frame["status"] = "generated"
        frame["asset_id"] = asset["asset_id"]
        frame["_made_now"] = True
        production["cost_actual_usd"] = (production.get("cost_actual_usd") or 0) + (
            asset.get("cost_usd") or 0
        )
        made += 1

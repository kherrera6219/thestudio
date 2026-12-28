"""studio_repair.py: change one thing in a filmed clip instead of filming the shot again.

The clip goes to the video model with what should be different. The answer is a new take of
the same shot, which the next cut uses; the clip before it stays, and can be put back in the
timeline. Omni is the only model of the studio that takes a clip, and only a short one.
"""

from __future__ import annotations

import asyncio
import functools
from collections.abc import Mapping
from typing import Any, Final

from . import (
    storage_takes,
    studio_generation,
    studio_jobs,
    studio_media,
    studio_timeline,
    work_pools,
)
from .studio import activity
from .studio.media_providers import (
    EDIT_VIDEO,
    MediaKind,
    MediaProviderRegistry,
    MediaRequest,
)
from .studio.production_records import ProductionError
from .studio.shoot import aspect_ratio
from .studio.timeline import MAX_REPAIR_S

EDITOR: Final[str] = "gemini"
STATUSES: Final[frozenset[str]] = frozenset({"in_production", "in_review"})


def editor_in(registry: MediaProviderRegistry) -> str:
    """The model that can change a clip; "" without one."""
    names = registry.provider_names(MediaKind.VIDEO)
    if EDITOR in names:
        return EDITOR
    return names[0] if names and names[0] in studio_generation.FREE_PROVIDERS else ""


def _editor(registry: MediaProviderRegistry) -> str:
    if name := editor_in(registry):
        return name
    raise ProductionError("only Google's video model can change a clip, and it is not set up")


def prompt_for(instruction: str) -> str:
    return (
        f"{' '.join(instruction.split()).rstrip('.')}. Keep everything else the same: the "
        "people, the place, the camera, the movement and the sound."
    )


@activity.step("EDITOR", doing="changing the clip")
async def repair_shot(
    settings: Any,
    production_id: str,
    shot_id: str,
    instruction: str,
    registry: MediaProviderRegistry,
    vault: dict[str, str],
) -> dict[str, Any]:
    """Order the change, and make its clip the take that plays."""
    production, film = await studio_timeline.film_of(settings, production_id)
    if production["status"] not in STATUSES:
        raise ProductionError("a clip is changed while the film is made or reviewed")
    item = next((i for i in film.cut.items if i.shot_id == shot_id), None)
    if item is None or item.still:
        raise LookupError("this shot has no clip in the cut")
    clip: Mapping[str, Any] = next(a for a in film.assets if a["asset_id"] == item.asset_id)
    seconds = float(clip.get("duration_s") or 0)
    if not 0 < seconds <= MAX_REPAIR_S:
        raise ProductionError(
            f"this clip is longer than {MAX_REPAIR_S:g} seconds, which the model can't change; "
            "send the shot back with a note to film it again"
        )
    provider = _editor(registry)
    data = await work_pools.media(studio_media.load_bytes, settings, str(clip["uri"]))
    prompt = prompt_for(instruction)

    async def save(take_id: str, **change: Any) -> None:
        await asyncio.to_thread(
            functools.partial(storage_takes.update_take, settings, production_id, take_id, **change)
        )

    take = await asyncio.to_thread(
        lambda: storage_takes.record_take(
            settings,
            production_id,
            shot_id,
            status="running",
            prompt=prompt,
            provider=provider,
            model=registry.provider_for(MediaKind.VIDEO, provider).model,
            metadata={"repair_of": item.asset_id, "asked": instruction[:1000]},
        )
    )
    try:
        asset = await studio_jobs.run_job(
            settings,
            registry,
            production_id,
            MediaRequest(
                kind=MediaKind.VIDEO,
                prompt=prompt,
                duration_s=seconds,
                aspect_ratio=aspect_ratio(production),
                options={EDIT_VIDEO: data},
                provider=provider,
            ),
            vault,
            role="clip",
            shot_id=shot_id,
            metadata={"take_id": take["take_id"], "repair_of": item.asset_id},
            owner="EDITOR",
        )
    except BaseException as exc:
        await asyncio.shield(
            save(take["take_id"], status="failed", review_notes=str(exc)[:500] or "stopped")
        )
        raise
    await save(take["take_id"], status="succeeded", asset_id=asset["asset_id"])
    await save(take["take_id"], status="selected")
    return {"production_id": production_id, "shot_id": shot_id, "asset": asset}

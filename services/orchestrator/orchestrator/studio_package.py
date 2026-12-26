"""studio_package.py — the Platform Packager's thumbnail (build-out PR 12).

An episode gets a thumbnail: an image generated from its best-scored shot,
against the same character and location references the shot used, with the
spend reserved like any other job. When generation is not possible the shot's
storyboard frame stands in, so the package is never left without one. Pure
rules live in ``studio/episode.py``.
"""

from __future__ import annotations

import asyncio
import functools
import logging
from typing import Any

from . import (
    job_stop,
    storage_assets,
    storage_shots,
    storage_spend,
    studio_generation,
    studio_jobs,
    studio_references,
    work_pools,
)
from . import storage_productions as sp
from .studio import episode
from .studio import shoot as plan_rules
from .studio.direction import directed_brief
from .studio.media_providers import (
    MediaKind,
    MediaProviderRegistry,
    MediaRequest,
    ProviderError,
)

LOGGER = logging.getLogger(__name__)


def _newest(assets: list[dict[str, Any]], role: str) -> dict[str, Any] | None:
    found = [
        a
        for a in assets
        if a.get("role") == role and not str(a.get("uri") or "").startswith("dryrun://")
    ]
    return max(found, key=lambda a: str(a.get("created_at") or ""), default=None)


def _fallback(
    settings: Any, production_id: str, assets: list[dict[str, Any]], shot_id: str, reason: str
) -> dict[str, Any] | None:
    """Reuse the shot's storyboard frame (or any frame) as the thumbnail."""
    frames = [
        a
        for a in assets
        if a.get("kind") == "image"
        and a.get("role") == "storyboard"
        and str(a.get("uri") or "").startswith("s3://")
    ]
    frame = next((a for a in frames if a.get("shot_id") == shot_id), None) or (
        frames[0] if frames else None
    )
    if frame is None:
        return None
    return storage_assets.record_asset(
        settings,
        production_id,
        kind="image",
        uri=frame["uri"],
        role=episode.THUMBNAIL_ROLE,
        shot_plan_id=frame.get("shot_id"),
        content_digest=frame.get("content_digest"),
        mime_type=frame.get("mime_type"),
        provider=frame.get("provider"),
        model=frame.get("model"),
        cost_usd=0,
        metadata={"source": "storyboard", "from_asset_id": frame["asset_id"], "reason": reason},
    )


async def make_thumbnail(
    settings: Any,
    production_id: str,
    vault: dict[str, str],
    *,
    registry: MediaProviderRegistry | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Make (or keep) the production's thumbnail and say where it came from."""
    job_stop.check()
    production = await asyncio.to_thread(sp.get_production, settings, production_id)
    if production is None:
        raise LookupError("production not found")
    assets = await asyncio.to_thread(
        storage_assets.list_assets, settings, production_id, limit=None
    )
    existing = _newest(assets, episode.THUMBNAIL_ROLE)
    if existing is not None and not force:
        return {"status": "existing", "asset_id": existing["asset_id"]}
    brief = directed_brief(production)
    plan = await asyncio.to_thread(storage_shots.get_shot_plan, settings, production_id)
    shot = episode.thumbnail_shot(plan)
    shot_id = str((shot or {}).get("id") or "")
    refs = plan_rules.shot_references(
        dict(shot or {}), studio_references.existing_references(assets)
    )
    images = await work_pools.media(studio_references.reference_images, settings, refs)
    media = MediaRequest(
        kind=MediaKind.IMAGE,
        prompt=episode.thumbnail_prompt(brief, shot),
        aspect_ratio=episode.THUMBNAIL_ASPECT,
        style=brief.visual_style,
        options={"reference_images": images} if images else {},
    )
    reason = ""
    try:
        registry = registry or studio_generation.registry_for(vault)
        asset = await studio_jobs.run_job(
            settings,
            registry,
            production_id,
            media,
            vault,
            role=episode.THUMBNAIL_ROLE,
            shot_id=shot_id or None,
            metadata={"source": "generated", "from_shot": shot_id},
        )
        return {"status": "generated", "asset_id": asset["asset_id"], "shot_id": shot_id}
    except storage_spend.SpendRefused as exc:
        reason = f"stopped at cap: {exc}"
    except (studio_generation.GenerationBlocked, studio_generation.GenerationEscalated) as exc:
        reason = f"prompt refused: {exc}"
    except (LookupError, ProviderError, studio_jobs.StorageUnavailable) as exc:
        reason = str(exc)
    LOGGER.info("thumbnail for %s falls back to a storyboard frame: %s", production_id, reason)
    fallback = await asyncio.to_thread(
        functools.partial(_fallback, settings, production_id, assets, shot_id, reason[:300])
    )
    if fallback is None:
        return {"status": "missing", "reason": reason[:300]}
    return {"status": "storyboard", "asset_id": fallback["asset_id"], "reason": reason[:300]}

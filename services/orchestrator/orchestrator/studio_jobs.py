"""studio_jobs.py: one paid generation job, for every department that makes media.

A job reserves its expected cost first (``storage_spend``), so parallel jobs cannot pass
the production's cap or the monthly cap, and settles with what the provider charged.
"""

from __future__ import annotations

import asyncio
import functools
import logging
from typing import Any, Final

from . import storage_productions as sp
from . import storage_spend, studio_generation
from .studio import activity
from .studio import shoot as plan
from .studio.media_providers import MediaProviderRegistry, MediaRequest, ProviderCharged

LOGGER = logging.getLogger(__name__)

# The role that owns each kind of generated asset; clips go to the shot's specialist.
ROLE_OWNERS: Final[dict[str, str]] = {
    plan.CHARACTER_REF_ROLE: "CHARACTER_DESIGNER",
    plan.LOCATION_REF_ROLE: "ENVIRONMENT_DESIGNER",
    "storyboard": "STORYBOARD",
    "thumbnail": "PACKAGER",
    "narration": "VOICE",
    "sfx": "SOUND_EFFECTS",
    "music": "COMPOSER",
}


class StorageUnavailable(RuntimeError):
    """Object storage refused the generated file."""


async def run_job(
    settings: Any,
    registry: MediaProviderRegistry,
    production_id: str,
    media: MediaRequest,
    vault: dict[str, str],
    *,
    role: str,
    shot_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    owner: str = "",
) -> dict[str, Any]:
    """One generation job, recorded as the work of the role that owns it."""
    with (
        activity.for_production(production_id),
        activity.working(owner or ROLE_OWNERS.get(role, ""), "LINE_PRODUCER"),
    ):
        return await _run_job(
            settings,
            registry,
            production_id,
            media,
            vault,
            role=role,
            shot_id=shot_id,
            metadata=metadata,
        )


async def _run_job(
    settings: Any,
    registry: MediaProviderRegistry,
    production_id: str,
    media: MediaRequest,
    vault: dict[str, str],
    *,
    role: str,
    shot_id: str | None,
    metadata: dict[str, Any] | None,
) -> dict[str, Any]:
    """Reserve, generate, store and record one asset.

    The reservation is released only when nothing was bought: a rights block,
    a refusal, or a provider error before the provider took the job. Once the
    provider has billed (a result came back, or a job it accepted was lost),
    the cost settles against the caps even when storing or recording fails.
    """
    estimate = registry.estimate(media)
    reservation = await asyncio.to_thread(
        storage_spend.reserve, settings, production_id, estimate, purpose=role
    )
    rid = reservation["reservation_id"]
    paid: float | None = None
    try:
        try:
            generation = await studio_generation.with_vault(
                vault, lambda: studio_generation.generate(registry, media)
            )
        except ProviderCharged as exc:
            paid = exc.cost_usd
            raise
        result = generation.result
        paid = float(result.cost_usd or 0)
        try:
            stored = await asyncio.to_thread(
                studio_generation.store, settings, production_id, result
            )
        except RuntimeError as exc:
            raise StorageUnavailable(str(exc)) from exc
        return await asyncio.to_thread(
            lambda: sp.record_asset(
                settings,
                production_id,
                kind=result.kind.value,
                uri=stored["uri"],
                role=role,
                shot_plan_id=shot_id,
                content_digest=stored["digest"],
                mime_type=result.mime_type or None,
                duration_s=result.duration_s,
                provider=result.provider,
                model=result.model,
                cost_usd=result.cost_usd,
                metadata={
                    **studio_generation.asset_metadata(generation),
                    "bytes": int(stored.get("bytes") or 0),
                    **(metadata or {}),
                },
                reservation_id=rid,
            )
        )
    except BaseException as exc:
        if paid is None:
            await asyncio.to_thread(storage_spend.release, settings, rid)
        else:
            note = type(exc).__name__
            try:
                await asyncio.to_thread(
                    functools.partial(
                        storage_spend.settle_without_asset,
                        settings,
                        production_id,
                        rid,
                        paid,
                        note=note,
                    )
                )
            except Exception:
                LOGGER.warning("could not settle paid job %s", rid, exc_info=True)
        raise

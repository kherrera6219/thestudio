"""studio_jobs.py: one paid generation job, for every department that makes media.

A job reserves its expected cost first (``storage_spend``), so parallel jobs cannot pass
the production's cap or the monthly cap, and settles with what the provider charged. The
reservation is marked as sent just before the order goes to the provider, so a job that is
cancelled or crashes after that counts at its estimate.
"""

from __future__ import annotations

import logging
from typing import Any, Final

from . import storage_assets, storage_spend, studio_generation, work_pools
from .spend_settling import finish, hold
from .studio import activity, progress
from .studio import shoot as plan
from .studio.media_providers import (
    MediaKind,
    MediaProviderRegistry,
    MediaRequest,
    PaidJob,
    ProviderNotCharged,
    current_paid_job,
)

LOGGER = logging.getLogger(__name__)

# The role that owns each kind of generated asset; clips go to the shot's specialist.
ROLE_OWNERS: Final[dict[str, str]] = {
    plan.CHARACTER_REF_ROLE: "CHARACTER_DESIGNER",
    plan.LOCATION_REF_ROLE: "ENVIRONMENT_DESIGNER",
    "storyboard": "STORYBOARD",
    "comic": "STORYBOARD",
    "thumbnail": "PACKAGER",
    "narration": "VOICE",
    "sfx": "SOUND_EFFECTS",
    "music": "COMPOSER",
}


class StorageUnavailable(RuntimeError):
    """Object storage refused the generated file."""

    api_code = "media_store_unavailable"


def _words(kind: MediaKind, shot_id: str | None, subject: str) -> str:
    """What the job makes, in words that fit after "while"."""
    if kind is MediaKind.IMAGE and subject:
        return f"making the picture of {subject.partition(':')[2].replace('-', ' ') or subject}"
    if kind is MediaKind.VIDEO and shot_id:
        return f"filming shot {shot_id}"
    if kind is MediaKind.VOICE and shot_id:
        return f"recording the narration of shot {shot_id}"
    if kind is MediaKind.SFX and shot_id:
        return f"making the sound of shot {shot_id}"
    return progress.words_for(kind.value)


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
        progress.part(media.kind.value),
        activity.working(
            owner or ROLE_OWNERS.get(role, ""),
            "LINE_PRODUCER",
            doing=_words(media.kind, shot_id, str((metadata or {}).get("subject") or "")),
            usual_s=progress.usual_s(media.kind.value),
        ),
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


def _paid_job(settings: Any, rid: str) -> PaidJob:
    """The job's record of its orders, saved on its reservation."""

    async def on_sending(provider: str) -> None:
        if not await finish(storage_spend.mark_submitted, settings, rid, provider):
            raise ProviderNotCharged("the spend reservation closed before the job was sent")

    async def on_accepted(provider_job_id: str) -> None:
        try:
            await finish(storage_spend.save_provider_job, settings, rid, provider_job_id)
        except Exception:
            # The order is running: a missing id must not lose the clip.
            LOGGER.warning("could not save the provider's id for job %s", rid, exc_info=True)

    return PaidJob(on_sending=on_sending, on_accepted=on_accepted)


async def _close_failed(settings: Any, production_id: str, rid: str, owed: float, why: str) -> None:
    """Close the reservation of a job that left no asset."""
    try:
        if owed > 0:
            await finish(
                storage_spend.settle_without_asset, settings, production_id, rid, owed, note=why
            )
        else:
            await finish(storage_spend.release, settings, rid)
    except Exception:
        # Left open, the reservation still counts, and ``settle_interrupted`` closes it.
        LOGGER.warning("could not close the reservation of failed job %s", rid, exc_info=True)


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

    A job that fails is released only when nothing was bought: it was never sent, or the
    provider certainly did not bill it (a refusal, a 4xx, a rate limit). Once an order is
    out, its cost settles against the caps whatever happens: the real price when it is
    known, the estimate when the answer was lost or the task was cancelled.
    """
    estimate = registry.estimate(media)
    reservation = await hold(
        settings, lambda: storage_spend.reserve(settings, production_id, estimate, purpose=role)
    )
    rid = reservation["reservation_id"]
    job = _paid_job(settings, rid)
    try:
        token = current_paid_job.set(job)
        try:
            generation = await studio_generation.with_vault(
                vault, lambda: studio_generation.generate(registry, media)
            )
        finally:
            current_paid_job.reset(token)
        result = generation.result
        try:
            stored = await work_pools.media(
                studio_generation.store, settings, production_id, result
            )
        except RuntimeError as exc:
            raise StorageUnavailable(str(exc)) from exc
        return await finish(
            storage_assets.record_asset,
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
            # With an earlier order the provider made, billed and withheld, if any.
            cost_usd=job.owed(estimate),
            metadata={
                **studio_generation.asset_metadata(generation),
                "bytes": int(stored.get("bytes") or 0),
                **(metadata or {}),
            },
            reservation_id=rid,
        )
    except BaseException as exc:
        await _close_failed(settings, production_id, rid, job.owed(estimate), type(exc).__name__)
        raise

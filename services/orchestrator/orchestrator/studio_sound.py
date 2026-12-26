"""studio_sound.py — the sound pass: effects under each shot and a score.

Runs after Creative QC and before the render. Each job reserves its cost like
any other generation (``studio_jobs.run_job``), and every prompt goes through
Legal. Sound never stops a production: a missing provider, a refusal, a
failure or the cap is recorded and the cut renders with what it has. Pure
rules live in ``studio/sound.py``.
"""

from __future__ import annotations

import asyncio
from typing import Any

from . import job_stop, storage_assets, storage_shots, storage_spend, studio_generation, studio_jobs
from . import storage_productions as sp
from .studio import activity, sound
from .studio.brief import normalize_brief
from .studio.media_providers import MediaKind, MediaProviderRegistry, MediaRequest, ProviderError

MAX_PARALLEL = 4


def _stored(assets: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    """Usable files of one kind; one the user's notes replace does not count."""
    return [
        a
        for a in assets
        if a.get("kind") == kind
        and not (a.get("metadata") or {}).get("superseded")
        and str(a.get("uri") or "").startswith(("s3://", "dryrun://"))
    ]


async def _job(
    settings: Any,
    registry: MediaProviderRegistry,
    production_id: str,
    media: MediaRequest,
    vault: dict[str, str],
    *,
    role: str,
    shot_id: str | None,
    metadata: dict[str, Any],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """One sound job. Returns (asset, problem); exactly one is set."""
    where = {"shot_id": shot_id} if shot_id else {"cue": role}
    try:
        asset = await studio_jobs.run_job(
            settings,
            registry,
            production_id,
            media,
            vault,
            role=role,
            shot_id=shot_id,
            metadata=metadata,
        )
    except storage_spend.SpendRefused as exc:
        return None, {**where, "reason": "cap", "detail": str(exc)}
    except (studio_generation.GenerationBlocked, studio_generation.GenerationEscalated) as exc:
        return None, {**where, "reason": "refused", "detail": str(exc)[:300]}
    except (ProviderError, studio_jobs.StorageUnavailable) as exc:
        return None, {**where, "reason": "failed", "detail": str(exc)[:300]}
    return asset, None


@activity.step("POST_SUPERVISOR", doing="making the sound")
async def run_sound(
    settings: Any,
    production_id: str,
    vault: dict[str, str],
    *,
    registry: MediaProviderRegistry | None = None,
) -> dict[str, Any]:
    """Generate the missing effects and the score. Returns the sound report."""
    job_stop.check()
    production = await asyncio.to_thread(sp.get_production, settings, production_id)
    if production is None:
        raise LookupError("production not found")
    registry = registry or studio_generation.registry_for(vault)
    brief = normalize_brief({"title": production["title"], **(production["brief"] or {})})[0]
    plan = await asyncio.to_thread(storage_shots.get_shot_plan, settings, production_id)
    assets = await asyncio.to_thread(
        storage_assets.list_assets, settings, production_id, limit=None
    )
    kinds = set(registry.configured_kinds())
    report: dict[str, Any] = {
        "effects_made": 0,
        "effects_existing": 0,
        "score": "existing",
        "skipped": [],
        "problems": [],
        "spent_usd": 0.0,
    }

    have = {str(a.get("shot_id")) for a in _stored(assets, "sfx") if a.get("shot_id")}
    report["effects_existing"] = len(have)
    if MediaKind.SFX in kinds:
        jobs = sound.effect_jobs(plan, brief, have)
        gate = asyncio.Semaphore(MAX_PARALLEL)

        async def effect(
            job: sound.EffectJob,
        ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
            async with gate:
                return await _job(
                    settings,
                    registry,
                    production_id,
                    MediaRequest(kind=MediaKind.SFX, prompt=job.prompt, duration_s=job.duration_s),
                    vault,
                    role=sound.SFX_ROLE,
                    shot_id=job.shot_id,
                    metadata={"cue": "effects", "gain_db": job.gain_db},
                )

        for asset, problem in await job_stop.all_done(*(effect(j) for j in jobs)):
            if asset is not None:
                report["effects_made"] += 1
                report["spent_usd"] += float(asset.get("cost_usd") or 0)
            else:
                report["problems"].append(problem)
    else:
        report["skipped"].append("effects: no sound-effects provider (add an ElevenLabs key)")

    if not _stored(assets, "music"):
        if MediaKind.MUSIC in kinds:
            wanted = str((production.get("metadata") or {}).get("score_wanted") or "")
            seconds = sound.score_seconds(float(brief.target_runtime_s or 0))
            asset, problem = await _job(
                settings,
                registry,
                production_id,
                MediaRequest(
                    kind=MediaKind.MUSIC,
                    prompt=sound.score_prompt(brief, wanted),
                    duration_s=seconds,
                ),
                vault,
                role=sound.SCORE_ROLE,
                shot_id=None,
                metadata={"cue": "score"},
            )
            if asset is not None:
                report["score"] = "made"
                report["spent_usd"] += float(asset.get("cost_usd") or 0)
            else:
                report["score"] = "missing"
                report["problems"].append(problem)
        else:
            report["score"] = "missing"
            report["skipped"].append("score: no music provider")
    report["spent_usd"] = round(report["spent_usd"], 4)
    await asyncio.to_thread(
        lambda: sp.update_production(settings, production_id, metadata={"sound": report})
    )
    return report

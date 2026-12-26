"""studio_narration.py — the narration pass: one narrator line per narrated shot.

Runs after Creative QC and before the sound pass. Each line reserves its cost
like any other generation (``studio_jobs.run_job``) and goes through Legal.
Unlike sound, narration carries the piece: a narrated shot without its line
is a problem the production run stops for, so a person decides whether to
render without it. Pure rules live in ``studio/narration.py``.
"""

from __future__ import annotations

import asyncio
from typing import Any

from . import job_stop, storage_assets, storage_shots, studio_generation
from . import storage_productions as sp
from .studio import activity, narration
from .studio.brief import normalize_brief
from .studio.media_providers import MediaKind, MediaProviderRegistry, MediaRequest
from .studio_sound import _job

MAX_PARALLEL = 4


def _have_lines(assets: list[dict[str, Any]]) -> set[str]:
    return {
        str(a["shot_id"])
        for a in assets
        if a.get("kind") == "voice"
        and a.get("role") == narration.NARRATION_ROLE
        and a.get("shot_id")
        and not (a.get("metadata") or {}).get("superseded")
        and str(a.get("uri") or "").startswith(("s3://", "dryrun://"))
    }


@activity.step("POST_SUPERVISOR", doing="recording the narration")
async def run_narration(
    settings: Any,
    production_id: str,
    vault: dict[str, str],
    *,
    registry: MediaProviderRegistry | None = None,
) -> dict[str, Any]:
    """Generate the missing narrator lines. Returns the narration report."""
    job_stop.check()
    production = await asyncio.to_thread(sp.get_production, settings, production_id)
    if production is None:
        raise LookupError("production not found")
    raw_brief = production.get("brief") or {}
    brief = normalize_brief({"title": production["title"], **raw_brief})[0]
    plan = await asyncio.to_thread(storage_shots.get_shot_plan, settings, production_id)
    assets = await asyncio.to_thread(
        storage_assets.list_assets, settings, production_id, limit=None
    )
    have = _have_lines(assets)
    voice = narration.narrator_voice(raw_brief)
    jobs = narration.narration_jobs(plan, brief, have, voice=voice)
    report: dict[str, Any] = {
        "lines_made": 0,
        "lines_existing": len(have),
        "lines_planned": len(jobs) + len(have),
        "voice": voice,
        "problems": [],
        "long_lines": [],
        "spent_usd": 0.0,
    }
    if jobs:
        registry = registry or studio_generation.registry_for(vault)
        if MediaKind.VOICE not in set(registry.configured_kinds()):
            report["problems"].append(
                {
                    "reason": "no voice provider",
                    "detail": "narration needs a text-to-speech provider",
                }
            )
        else:
            shots = {str(s.get("id")): s for scene in plan for s in scene.get("shots") or []}
            gate = asyncio.Semaphore(MAX_PARALLEL)

            async def line(job: narration.NarrationJob) -> tuple[Any, Any]:
                async with gate:
                    return await _job(
                        settings,
                        registry,
                        production_id,
                        MediaRequest(
                            kind=MediaKind.VOICE,
                            prompt=job.text,
                            duration_s=job.duration_s,
                            options={"voice": job.voice, "delivery": job.delivery},
                        ),
                        vault,
                        role=narration.NARRATION_ROLE,
                        shot_id=job.shot_id,
                        metadata={"cue": "narration", "text": job.text, "voice": job.voice},
                    )

            results = await job_stop.all_done(*(line(j) for j in jobs))
            for job, (asset, problem) in zip(jobs, results, strict=True):
                if asset is None:
                    report["problems"].append(problem)
                    continue
                report["lines_made"] += 1
                report["spent_usd"] += float(asset.get("cost_usd") or 0)
                shot_s = float((shots.get(job.shot_id) or {}).get("duration_s") or 0)
                if narration.runs_long(asset.get("duration_s"), shot_s):
                    report["long_lines"].append(
                        {
                            "shot_id": job.shot_id,
                            "line_s": asset.get("duration_s"),
                            "shot_s": shot_s,
                        }
                    )
    report["spent_usd"] = round(report["spent_usd"], 4)
    report["status"] = "incomplete" if report["problems"] else "complete"
    await asyncio.to_thread(
        lambda: sp.update_production(settings, production_id, metadata={"narration": report})
    )
    return report

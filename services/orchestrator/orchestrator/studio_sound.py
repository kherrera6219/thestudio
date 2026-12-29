"""studio_sound.py — the sound pass: effects for each shot and a score.

Runs after Creative QC and before the render. The Sound Effects role watches each clip and
says what is heard and when (``studio/spotting.py``); its answer is kept on the shot, so that
carrying on after a stop watches and buys nothing twice. Each job reserves its cost like
any other generation (``studio_jobs.run_job``), and every prompt goes through
Legal. Sound never stops a production: a missing provider, a refusal, a
failure or the cap is recorded and the cut renders with what it has. Pure
rules live in ``studio/sound.py``.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from . import (
    job_stop,
    render_client,
    storage_assets,
    storage_shots,
    storage_spend,
    studio_generation,
    studio_intake,
    studio_jobs,
    studio_media,
    studio_render,
    work_pools,
)
from . import storage_productions as sp
from .llm_delegation.config import thinking
from .studio import activity, edit, progress, sound, spotting, watching
from .studio.brief import normalize_brief
from .studio.media_providers import MediaKind, MediaProviderRegistry, MediaRequest, ProviderError
from .studio.production_records import ProductionError

LOGGER = logging.getLogger(__name__)

SOUND_AGENT_ID: Final[str] = "STUDIO-25-SOUND-EFFECTS"
MAX_PARALLEL = 4
# What the record of a production run keeps of the sound report.
SUMMARY: Final[tuple[str, ...]] = (
    "effects_made",
    "effects_timed",
    "effects_existing",
    "shots_watched",
    "score",
    "skipped",
    "problems",
)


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


@dataclass(frozen=True, slots=True)
class _Shown:
    """The clip of a shot and the part of it that the film shows."""

    asset: Mapping[str, Any]
    versions: list[str]
    start_s: float
    end_s: float


async def _shown_clips(settings: Any, production: dict[str, Any]) -> dict[str, _Shown]:
    """The clip of every shot as the film would be cut now."""
    try:
        film = await studio_render.gather(settings, production, allow_gaps=True)
    except ProductionError:
        return {}  # nothing filmed yet
    by_id = {str(a["asset_id"]): a for a in film.assets}
    return {
        item.shot_id: _Shown(
            by_id[item.asset_id],
            spotting.versions(by_id[item.asset_id], by_id),
            item.in_s,
            round(item.in_s + item.duration_s, 3),
        )
        for item in film.cut.items
        if not item.still
    }


async def _watch(
    settings: Any,
    production_id: str,
    brief: Any,
    shot: Mapping[str, Any],
    clip: _Shown,
    client: render_client.RenderClient,
    most: int,
) -> spotting.Spotting | None:
    """What the Sound Effects role finds in one clip; None when it could not be watched."""
    asset = clip.asset
    # Only Gemini takes video and sound; another model sees the pictures alone.
    watches = studio_intake.takes_video(SOUND_AGENT_ID)
    try:
        data = await work_pools.media(studio_media.load_bytes, settings, str(asset["uri"]))
        times = spotting.frame_times(clip.start_s, clip.end_s)
        sampled = await client.keyframes(
            {
                "name": edit.input_name(str(asset["asset_id"]), str(asset["uri"])),
                "data": base64.b64encode(data).decode("ascii"),
                "count": len(times),
                "at_s": times,
                "audio": watches,
                "video": watches,
            }
        )
    except ProductionError, render_client.RenderUnavailable, render_client.RenderFailed:
        LOGGER.warning(
            "shot %s of %s could not be watched for sound", shot["id"], production_id, exc_info=True
        )
        return None
    video = watching.video_block("The clip, from 0s", sampled)
    prompt = spotting.build_prompt(
        brief,
        shot,
        start_s=clip.start_s,
        end_s=clip.end_s,
        # The video has a time for each of its pictures; stills would only cost more.
        frames=[] if video else list(sampled.get("frames") or []),
        audio_b64="" if video else str(sampled.get("audio_b64") or ""),
        video=video,
        most=most,
    )
    with activity.for_production(production_id), thinking("low"):
        raw, _model = await studio_intake._call_json(SOUND_AGENT_ID, prompt, progress.SPOT)
    return spotting.parse(raw, start_s=clip.start_s, end_s=clip.end_s, most=most)


@dataclass(slots=True)
class _Spotter:
    """Finds what each shot should sound like, and keeps it on the shot."""

    settings: Any
    production_id: str
    brief: Any
    clips: dict[str, _Shown]
    client: render_client.RenderClient | None
    most: int
    watched: int = 0

    def saved(self, shot: Mapping[str, Any]) -> dict[str, Any] | None:
        """The spotting of an earlier run, when it is still of what the film shows."""
        kept: Any = (shot.get("metadata") or {}).get(spotting.SPOTTING)
        clip = self.clips.get(str(shot["id"]))
        if clip is not None and spotting.still_fits(kept, clip.versions, clip.start_s, clip.end_s):
            return dict(kept)
        return None

    async def spot(self, shot: Mapping[str, Any], *, watch: bool = True) -> dict[str, Any]:
        """Watch the shot's clip. Without one, its description has to do."""
        clip, found = self.clips.get(str(shot["id"])), None
        if watch and clip is not None and self.client is not None and self.most:
            found = await _watch(
                self.settings, self.production_id, self.brief, shot, clip, self.client, self.most
            )
        record = {
            **(found or spotting.Spotting("")).to_dict(),
            "id": f"spot-{uuid.uuid4()}",
            "asset_id": str(clip.asset["asset_id"]) if clip else "",
            "from_s": clip.start_s if clip else 0.0,
            "to_s": clip.end_s if clip else float(shot.get("duration_s") or 0),
            "at": datetime.now(UTC).isoformat(),
        }
        await asyncio.to_thread(
            storage_shots.merge_shot_metadata,
            self.settings,
            self.production_id,
            str(shot["id"]),
            {spotting.SPOTTING: record},
        )
        self.watched += found is not None
        return record

    async def spot_all(self, shots: list[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
        """Every shot's spotting. Side by side the calls hold more money than they spend, so
        one that finds none left tries again by itself, and then does without watching."""
        gate = asyncio.Semaphore(MAX_PARALLEL)
        records: dict[str, dict[str, Any]] = {}
        refused: list[Mapping[str, Any]] = []

        async def one(shot: Mapping[str, Any]) -> None:
            async with gate:
                job_stop.check()
                try:
                    records[str(shot["id"])] = self.saved(shot) or await self.spot(shot)
                except storage_spend.SpendRefused:
                    refused.append(shot)

        await job_stop.all_done(*(one(shot) for shot in shots))
        for shot in refused:
            job_stop.check()
            try:
                records[str(shot["id"])] = await self.spot(shot)
            except storage_spend.SpendRefused:
                records[str(shot["id"])] = await self.spot(shot, watch=False)
        return records


def _finished(shot: Mapping[str, Any], made: list[dict[str, Any]]) -> bool:
    """Whether the shot has its effect from before clips were watched, or for a still."""
    kept = (shot.get("metadata") or {}).get(spotting.SPOTTING) or {}
    return bool(made) and not kept.get("asset_id")


async def _missing_effects(
    spotter: _Spotter, plan: list[dict[str, Any]], assets: list[dict[str, Any]]
) -> tuple[list[sound.EffectJob], int]:
    """The effects to make now, and how many shots have all of theirs."""
    made: dict[str, list[dict[str, Any]]] = {}
    for asset in _stored(assets, "sfx"):
        made.setdefault(str(asset.get("shot_id") or ""), []).append(asset)
    shots = sound.shots_with_sound(plan)
    waiting = [s for s in shots if not _finished(s, made.get(str(s["id"]), []))]
    records = await spotter.spot_all(waiting)
    jobs: list[sound.EffectJob] = []
    complete = len(shots) - len(waiting)
    for shot in waiting:
        sid = str(shot["id"])
        record, clip = records[sid], spotter.clips.get(sid)
        have = [
            sound.cue_key(a["metadata"])
            for a in made.get(sid, [])
            if (a.get("metadata") or {}).get("spotting") == record["id"]
        ]
        seconds = clip.end_s - clip.start_s if clip else float(shot["duration_s"])
        marks = {"spotting": record["id"], "clip_asset_id": record["asset_id"]}
        missing = sound.effect_jobs(
            shot,
            spotter.brief,
            spotting.from_dict(record),
            seconds=seconds,
            marks=marks,
            have=have,
        )
        jobs += missing
        complete += bool(have) and not missing
    return jobs, complete


async def _make_effects(
    settings: Any,
    registry: MediaProviderRegistry,
    production_id: str,
    vault: dict[str, str],
    jobs: list[sound.EffectJob],
    report: dict[str, Any],
) -> None:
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
                metadata={**job.metadata, "gain_db": job.gain_db},
            )

    for asset, problem in await job_stop.all_done(*(effect(j) for j in jobs)):
        if asset is not None:
            report["effects_made"] += 1
            report["effects_timed"] += asset["metadata"]["cue"] == spotting.MOMENT
            report["spent_usd"] += float(asset.get("cost_usd") or 0)
        else:
            report["problems"].append(problem)


def _client_or_none() -> render_client.RenderClient | None:
    try:
        return render_client.default_client()
    except render_client.RenderUnavailable:
        return None


@activity.step("POST_SUPERVISOR", doing="making the sound")
async def run_sound(
    settings: Any,
    production_id: str,
    vault: dict[str, str],
    *,
    registry: MediaProviderRegistry | None = None,
    client: render_client.RenderClient | None = None,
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
        "effects_timed": 0,
        "effects_existing": 0,
        "shots_watched": 0,
        "score": "existing",
        "skipped": [],
        "problems": [],
        "spent_usd": 0.0,
    }

    if MediaKind.SFX in kinds:
        spotter = _Spotter(
            settings,
            production_id,
            brief,
            await _shown_clips(settings, production),
            client or _client_or_none(),
            spotting.moments_each(len(sound.shots_with_sound(plan))),
        )
        jobs, report["effects_existing"] = await studio_generation.with_vault(
            vault, lambda: _missing_effects(spotter, plan, assets)
        )
        report["shots_watched"] = spotter.watched
        await _make_effects(settings, registry, production_id, vault, jobs, report)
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
                    prompt=sound.score_prompt(brief, wanted, sound.music_notes(plan)),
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

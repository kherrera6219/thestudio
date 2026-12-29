"""studio_dailies.py: the draft of a film that is not finished, and what the reviewers see in it.

``make_draft`` joins the newest clip of every shot, rejected ones too, so the film can be
watched at any time. It is a video for looking at, not a master: it can't be approved or
delivered, and only the render worker works on it, so it costs nothing. ``compare_notes``
lets the reviewers watch it before failed shots are filmed again (``studio/dailies.py``).
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import functools
import logging
import tempfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import (
    job_stop,
    render_client,
    storage_assets,
    storage_shots,
    storage_spend,
    storage_takes,
    studio_final,
    studio_intake,
    studio_media,
    studio_render,
    studio_shot_review,
    work_pools,
)
from . import storage_productions as sp
from .llm_delegation.config import thinking
from .studio import activity, edit, final_review, flow, provenance, retakes, watching
from .studio import dailies as rules
from .studio import qc as qc_rules
from .studio.brief import normalize_brief
from .studio.platform_specs import PlatformSpec
from .studio.production_records import ProductionError
from .studio.storage_policy import DRAFT_ROLE

LOGGER = logging.getLogger(__name__)

# A draft is for looking at, so it is never larger than this.
_SHAPES = {"9:16": (1080, 1920), "16:9": (1920, 1080)}


def _as_filmed(platform: PlatformSpec, clips: list[dict[str, Any]]) -> PlatformSpec:
    """The platform in the shape most clips have, so that a draft never hides their sides."""
    shapes = Counter(
        str(((c.get("metadata") or {}).get("provider_metadata") or {}).get("aspect_ratio") or "")
        for c in clips
    )
    shape = shapes.most_common(1)[0][0] if shapes else ""
    if shape not in _SHAPES:
        shape = platform.aspect_ratio
    if shape not in _SHAPES:
        return platform
    width, height = _SHAPES[shape]
    return dataclasses.replace(platform, aspect_ratio=shape, width=width, height=height)


@activity.step("EDITOR", doing="joining the clips into a draft")
async def make_draft(
    settings: Any, production_id: str, *, client: render_client.RenderClient
) -> dict[str, Any]:
    """Join the clips there are into one draft; the last one is kept if nothing has changed."""
    production = await asyncio.to_thread(sp.get_production, settings, production_id)
    if production is None:
        raise LookupError("production not found")
    plan = await asyncio.to_thread(storage_shots.get_shot_plan, settings, production_id)
    assets = await asyncio.to_thread(
        storage_assets.list_assets, settings, production_id, limit=None
    )
    selected = await asyncio.to_thread(storage_takes.selected_assets, settings, production_id, plan)
    cut = edit.build_cut(plan, assets, selected_assets=selected, with_rejected=True)
    looked = (production.get("metadata") or {}).get(flow.REPORT)
    cut = flow.smooth(cut, looked, plan)
    if all(item.still for item in cut.items):
        raise ProductionError("there is no clip to watch yet")
    by_id = {a["asset_id"]: a for a in assets}
    music, voice = studio_render._audio_beds(assets, cut)
    sounds = ([music] if music else []) + voice
    parts = [i.asset_id for i in cut.items] + [str(a["asset_id"]) for a in sounds]
    joins = [[i.in_s, i.duration_s, i.enter] for i in cut.items]
    last = (production.get("metadata") or {}).get("draft") or {}
    rejected = {
        str(s["id"]) for scene in plan for s in scene["shots"] if s.get("status") == "rejected"
    }
    sent_back = [i.shot_id for i in cut.items if i.shot_id in rejected]
    same = last.get("parts") == parts and last.get("joins", joins) == joins
    if same and last.get("asset_id") in by_id:
        kept = {**last, "rejected": sent_back}
        if kept != last:  # a clip was sent back, or accepted, since the draft was made
            await asyncio.to_thread(
                functools.partial(
                    sp.update_production, settings, production_id, metadata={"draft": kept}
                )
            )
        return kept
    asked = production.get("brief") or {}
    brief, _ = normalize_brief({"title": production.get("title"), **asked})
    clips = [by_id[i.asset_id] for i in cut.items if not i.still]
    platform = _as_filmed(edit.masters_for(list(brief.platforms))[0], clips)
    asset = await _render(settings, production, client, cut, platform, music, voice, sounds, by_id)
    draft = {
        "asset_id": asset["asset_id"],
        "at": datetime.now(UTC).isoformat(),
        "duration_s": cut.duration_s,
        "parts": parts,
        "joins": joins,
        "rejected": sent_back,
        "stills": [i.shot_id for i in cut.items if i.still],
        "missing": cut.gaps,
    }
    await asyncio.to_thread(
        functools.partial(sp.update_production, settings, production_id, metadata={"draft": draft})
    )
    return draft


async def _render(
    settings: Any,
    production: dict[str, Any],
    client: render_client.RenderClient,
    cut: edit.Cut,
    platform: PlatformSpec,
    music: dict[str, Any] | None,
    voice: list[dict[str, Any]],
    sounds: list[dict[str, Any]],
    by_id: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    production_id = production["production_id"]
    spec = edit.render_spec(
        cut,
        platform,
        cues=edit.caption_cues(cut),
        music=music,
        voice=voice,
        color_match=studio_render.color_match_on(),
    )
    # Longer than the platform takes is a problem of the finished film, not of a draft.
    spec.pop("max_duration_s", None)
    used = [*(by_id[i.asset_id] for i in cut.items), *sounds]
    spec["metadata"] = provenance.embedded_tags(
        provenance.ingredients_manifest(production, platform.key, used)
    )
    sources = studio_render._input_files([(str(a["asset_id"]), str(a["uri"])) for a in used])
    with tempfile.TemporaryDirectory(prefix="studio-draft-") as scratch:
        path = str(Path(scratch) / "draft.mp4")
        result = await job_stop.unless_stopped(
            studio_render._render_to_file(settings, client, spec, sources, None, path)
        )
        stored = await work_pools.media(
            studio_media.put_file, settings, production_id, "video", path, "video/mp4", "mp4"
        )
    measured = result.get("measurements") or {}
    return await asyncio.to_thread(
        functools.partial(
            storage_assets.record_asset,
            settings,
            production_id,
            kind="video",
            uri=stored["uri"],
            role=DRAFT_ROLE,
            content_digest=stored["digest"],
            mime_type="video/mp4",
            duration_s=measured.get("duration_s"),
            width=measured.get("width"),
            height=measured.get("height"),
            provider="render-worker",
            model="ffmpeg",
            cost_usd=0,
            metadata={
                "aspect_ratio": platform.aspect_ratio,
                "measurements": measured,
                "shots": [i.shot_id for i in cut.items],
                "shot_seconds": [i.duration_s for i in cut.items],
                "bytes": stored["bytes"],
            },
        )
    )


async def draft_or_none(
    settings: Any, production_id: str, *, client: render_client.RenderClient
) -> dict[str, Any] | None:
    """The draft, for a run that goes on without it."""
    try:
        return await make_draft(settings, production_id, client=client)
    except ProductionError:
        return None
    except Exception:
        LOGGER.warning("the draft of %s could not be made", production_id, exc_info=True)
        return None


@activity.step(doing="comparing notes on the draft")
async def compare_notes(
    settings: Any,
    production_id: str,
    brief: Any,
    reviews: list[qc_rules.ShotReview],
    failed: list[str],
    *,
    client: render_client.RenderClient,
) -> dict[str, retakes.Fix]:
    """Let the reviewers watch the draft together. Returns the agreed fix per failed shot, and
    one for each other shot that breaks the story at a cut.

    The notes only improve the fixes, so nothing here can fail the run.
    """
    if len(reviews) < 2:
        return {}
    draft = await draft_or_none(settings, production_id, client=client)
    if draft is None:
        return {}
    report: dict[str, Any] = {
        "draft_asset_id": draft["asset_id"],
        "at": datetime.now(UTC).isoformat(),
        "status": "not_compared",
    }
    fixes: dict[str, retakes.Fix] = {}
    try:
        fixes = await _compare(settings, production_id, brief, reviews, failed, client, report)
    except storage_spend.SpendRefused as exc:
        report["reason"] = f"stopped at cap: {exc}"
    except Exception as exc:
        LOGGER.warning("comparing notes on %s failed", production_id, exc_info=True)
        report["reason"] = f"the draft could not be reviewed ({type(exc).__name__})"
    await asyncio.to_thread(
        functools.partial(
            sp.update_production, settings, production_id, metadata={"dailies": report}
        )
    )
    return fixes


async def _compare(
    settings: Any,
    production_id: str,
    brief: Any,
    reviews: list[qc_rules.ShotReview],
    failed: list[str],
    client: render_client.RenderClient,
    report: dict[str, Any],
) -> dict[str, retakes.Fix]:
    asset = await asyncio.to_thread(
        storage_assets.get_asset, settings, production_id, report["draft_asset_id"]
    )
    if asset is None:
        report["reason"] = "the draft is missing"
        return {}
    metadata = asset.get("metadata") or {}
    if int(metadata.get("bytes") or 0) > final_review.MAX_MASTER_BYTES:
        report["reason"] = "the draft is too large to review in one piece"
        return {}
    shots = [str(s) for s in metadata.get("shots") or []]
    order = list(zip(shots, metadata.get("shot_seconds") or [], strict=False))
    data = await work_pools.media(studio_media.load_bytes, settings, str(asset["uri"]))
    payload = {
        "name": edit.input_name(str(asset["asset_id"]), str(asset["uri"])),
        "data": base64.b64encode(data).decode("ascii"),
    }
    watches = studio_intake.takes_video(studio_shot_review.CREATIVE_QC_AGENT_ID)
    times = rules.frame_times(order, middles=not watches)
    frames: list[dict[str, Any]] = []
    audio = video = ""
    for first in range(0, len(times), rules.FRAMES_AT_ONCE):
        wanted = times[first : first + rules.FRAMES_AT_ONCE]
        whole = first == 0  # the sound and the video come once
        sampled = await client.keyframes(
            {**payload, "at_s": wanted, "audio": whole, "video": whole}
        )
        frames += sampled.get("frames") or []
        if whole:
            audio = str(sampled.get("audio_b64") or "")
            video = watching.video_block("The draft", sampled)
    plan = await asyncio.to_thread(storage_shots.get_shot_plan, settings, production_id)
    mix = await studio_final.review_mix(
        brief,
        plan,
        metadata.get("measurements") or {},
        frames,
        audio,
        video=video,
        draft=True,
    )
    report["film_notes"] = mix["notes"] if mix else []
    descriptions = {
        str(s["id"]): str(s.get("description") or "") for scene in plan for s in scene["shots"]
    }
    prompt = rules.build_prompt(
        brief,
        reviews,
        descriptions,
        failed=failed,
        order=order,
        frames=frames,
        film_notes=report["film_notes"],
        video=video if watches else "",
    )
    # On the first real film the model thought until its answer had no room left, for $0.73.
    with thinking("low"):
        raw, model = await studio_intake._call_json(
            studio_shot_review.CREATIVE_QC_AGENT_ID, prompt, "studio compare notes"
        )
    notes = rules.parse(raw, [review.shot_id for review in reviews])
    if notes is None:
        report["reason"] = "no model could compare the notes"
        return {}
    report |= {
        "status": "compared",
        "model": model,
        "summary": notes.summary,
        "between_shots": notes.between_shots,
    }
    return notes.fixes

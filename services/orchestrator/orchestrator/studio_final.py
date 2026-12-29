"""studio_final.py: the Mix Reviewer, the Director and Legal screen the finished cut."""

from __future__ import annotations

import asyncio
import base64
import logging
from datetime import UTC, datetime
from typing import Any

from . import (
    job_stop,
    render_client,
    storage_assets,
    storage_shots,
    storage_spend,
    studio_intake,
    studio_media,
    work_pools,
)
from . import storage_productions as sp
from .spend_settling import finish
from .studio import activity, edit, watching
from .studio import final_review as rules
from .studio.brief import ProductionBrief
from .studio.direction import directed_brief

LOGGER = logging.getLogger(__name__)

MIX_REVIEWER_AGENT_ID = "STUDIO-22-MIX-REVIEWER"
DIRECTOR_AGENT_ID = "STUDIO-02-DIRECTOR"


@activity.step(doing="screening the cut")
async def review_cut(
    settings: Any,
    production_id: str,
    master_asset_id: str,
    *,
    client: render_client.RenderClient,
) -> dict[str, Any]:
    """Review one master and keep the notes as ``metadata.final_review``.

    The review advises, so nothing here can fail the run: a problem is reported as the
    reason there are no notes.
    """
    report: dict[str, Any] = {
        "master_asset_id": master_asset_id,
        "at": datetime.now(UTC).isoformat(),
        "status": "not_reviewed",
    }
    try:
        await _review(settings, production_id, master_asset_id, client, report)
    except job_stop.StopRequested, asyncio.CancelledError:
        if job_stop.asked():
            report["reason"] = "the run was stopped before the review was done"
            await finish(
                sp.update_production, settings, production_id, metadata={"final_review": report}
            )
        raise
    except storage_spend.SpendRefused as exc:
        report["reason"] = f"stopped at cap: {exc}"
    except Exception as exc:
        LOGGER.warning("the final review of %s failed", production_id, exc_info=True)
        report["reason"] = f"the review could not run ({type(exc).__name__})"
    await asyncio.to_thread(
        lambda: sp.update_production(settings, production_id, metadata={"final_review": report})
    )
    return report


async def review_mix(
    brief: ProductionBrief,
    plan: list[dict[str, Any]],
    measurements: dict[str, Any],
    frames: list[dict[str, Any]],
    audio_b64: str,
    *,
    video: str = "",
    draft: bool = False,
) -> dict[str, Any] | None:
    """The Mix Reviewer's notes on a cut or a draft; None when no model answered."""
    # Another model than Gemini reviews the pictures alone.
    if not studio_intake.takes_video(MIX_REVIEWER_AGENT_ID):
        audio_b64 = video = ""
    elif video:
        audio_b64 = ""  # the video has its sound
    raw, model = await studio_intake._call_json(
        MIX_REVIEWER_AGENT_ID,
        rules.build_mix_prompt(
            brief, plan, measurements, frames=frames, audio_b64=audio_b64, video=video, draft=draft
        ),
        "studio mix review",
    )
    return rules.parse_mix(
        raw, heard=bool(audio_b64 or video) and model.startswith("gemini/"), model=model
    )


async def _review(
    settings: Any,
    production_id: str,
    master_asset_id: str,
    client: render_client.RenderClient,
    report: dict[str, Any],
) -> None:
    production = await asyncio.to_thread(sp.get_production, settings, production_id)
    masters = await asyncio.to_thread(
        storage_assets.list_assets, settings, production_id, kind="master", limit=None
    )
    master = next((m for m in masters if m["asset_id"] == master_asset_id), None)
    if production is None or master is None:
        report["reason"] = "the master is missing"
        return
    metadata = master.get("metadata") or {}
    if int(metadata.get("bytes") or 0) > rules.MAX_MASTER_BYTES:
        report["reason"] = "the master is too large to review in one piece"
        return
    data = await work_pools.media(studio_media.load_bytes, settings, str(master["uri"]))
    sampled = await client.keyframes(
        {
            "name": edit.input_name(master_asset_id, str(master["uri"])),
            "data": base64.b64encode(data).decode("ascii"),
            "count": rules.FRAMES,
            "audio": True,
            "video": True,
        }
    )
    frames = list(sampled.get("frames") or [])
    brief = directed_brief(production)
    plan = await asyncio.to_thread(storage_shots.get_shot_plan, settings, production_id)
    video = watching.video_block("The film", sampled)
    mix = await review_mix(
        brief,
        plan,
        metadata.get("measurements") or {},
        frames,
        str(sampled.get("audio_b64") or ""),
        video=video,
    )
    vision = (production.get("metadata") or {}).get("direction")
    seen = video if studio_intake.takes_video(DIRECTOR_AGENT_ID) else ""
    raw, model = await studio_intake._call_json(
        DIRECTOR_AGENT_ID,
        rules.build_director_prompt(brief, plan, vision, mix, frames=frames, video=seen),
        "studio director review",
    )
    director = rules.parse_director(raw, model=model)
    report["mix"] = mix
    report["director"] = director
    if mix or director:
        report["status"] = "reviewed"
    else:
        report["reason"] = "no model could review the cut"
    # Last, so that a failure here leaves the notes above.
    raw, model = await studio_intake._call_json(
        studio_intake.LEGAL_AGENT_ID,
        rules.build_legal_prompt(brief, frames=frames),
        "studio film rights review",
    )
    report["legal"] = rules.parse_legal(raw, model=model)

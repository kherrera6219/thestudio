"""studio_shot_review.py: Creative QC looks at one shot, or picks the better of its takes."""

from __future__ import annotations

import asyncio
import base64
import functools
import logging
from datetime import UTC, datetime
from typing import Any

from . import (
    render_client,
    storage_shots,
    storage_takes,
    studio_intake,
    studio_media,
    studio_references,
    work_pools,
)
from .studio import edit, routing
from .studio import qc as rules
from .studio import shoot as plan

LOGGER = logging.getLogger(__name__)

CREATIVE_QC_AGENT_ID = "STUDIO-36-CREATIVE-QC"

MAX_REFERENCE_IMAGES = 3
# A shot of up to ten seconds; with fewer, a fault between two of them goes unseen.
KEYFRAMES = 5

# One clip's trouble. A render worker that can't be reached still ends the run.
UNREADABLE = (render_client.RenderFailed, studio_media.MissingMedia)


def _comparable_takes(
    takes: list[dict[str, Any]], assets_by_id: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """The newest succeeded take per model, when at least two models made one."""
    newest: dict[str, dict[str, Any]] = {}
    for take in takes:
        asset = assets_by_id.get(str(take.get("asset_id") or ""))
        if take.get("status") not in {"succeeded", "selected"} or asset is None:
            continue
        if str(asset.get("uri") or "").startswith("dryrun://"):
            continue
        provider = str(take.get("provider") or "")
        if provider and int(take.get("take_number") or 0) >= int(
            newest.get(provider, {}).get("take_number") or 0
        ):
            newest[provider] = take
    return list(newest.values()) if len(newest) > 1 else []


async def compare_takes(
    settings: Any,
    production_id: str,
    shot: dict[str, Any],
    takes: list[dict[str, Any]],
    assets_by_id: dict[str, dict[str, Any]],
    **review_args: Any,
) -> tuple[dict[str, Any], rules.ShotReview, dict[str, Any]] | None:
    """Score each model's take, record the winner on the shot, return its clip and review."""
    reviews: dict[str, rules.ShotReview] = {}
    for take in takes:
        try:
            reviews[str(take["take_id"])] = await review_shot(
                settings, production_id, shot, assets_by_id[str(take["asset_id"])], **review_args
            )
        except UNREADABLE:
            # The other model's take can still win; with none left, the shot's clip is reviewed.
            LOGGER.warning(
                "take %s of shot %s could not be read", take["take_id"], shot["id"], exc_info=True
            )
    scored = [
        {**take, "score": reviews[str(take["take_id"])].overall}
        for take in takes
        if str(take["take_id"]) in reviews
    ]
    if not scored:
        return None
    winner = routing.pick_winner(scored)
    if winner is None:
        return None
    shot_type = str(((shot.get("metadata") or {}).get("route") or {}).get("shot_type") or "")
    record = {
        **routing.comparison_record(scored, winner, shot_type=shot_type),
        "at": datetime.now(UTC).isoformat(),
    }
    review = reviews[str(winner["take_id"])]
    clip = assets_by_id[str(winner["asset_id"])]
    await asyncio.to_thread(
        storage_shots.merge_shot_metadata,
        settings,
        production_id,
        str(shot["id"]),
        {
            "model_comparison": record,
            "qc": {
                **review.to_dict(),
                "asset_id": clip["asset_id"],
                "at": record["at"],
                "compared": True,
            },
        },
    )
    return clip, review, record


async def _take_for(
    settings: Any, production_id: str, shot_id: str, asset_id: str
) -> dict[str, Any] | None:
    takes = await asyncio.to_thread(storage_takes.list_takes, settings, production_id, shot_id)
    return next((t for t in takes if t.get("asset_id") == asset_id), None)


async def review_shot(
    settings: Any,
    production_id: str,
    shot: dict[str, Any],
    clip: dict[str, Any],
    *,
    brief: Any,
    references: dict[str, dict[str, Any]],
    neighbours: list[str],
    client: render_client.RenderClient,
    before: dict[str, Any] | None = None,
) -> rules.ShotReview:
    """Sample keyframes, ask Creative QC, and record the verdict on the take and the shot.

    ``before`` is the last picture of the shot before it in the same place.
    """
    data = await work_pools.media(studio_media.load_bytes, settings, str(clip["uri"]))
    sampled = await client.keyframes(
        {
            "name": edit.input_name(clip["asset_id"], clip["uri"]),
            "data": base64.b64encode(data).decode("ascii"),
            "count": KEYFRAMES,
            "audio": True,
        }
    )
    refs = plan.shot_references(shot, references)[:MAX_REFERENCE_IMAGES]
    loaded = await work_pools.media(studio_references.loaded_references, settings, refs)
    # Only Gemini takes sound; another model reviews the picture alone.
    hears = studio_intake._delegation()._agent_recommendation(CREATIVE_QC_AGENT_ID)
    audio = str(sampled.get("audio_b64") or "") if hears.get("provider") == "gemini" else ""
    prompt = rules.build_review_prompt(
        brief,
        shot,
        frames=list(sampled.get("frames") or []),
        references=[
            (
                str((ref.get("metadata") or {}).get("subject") or ref.get("role")),
                img["mimeType"],
                img["bytesBase64Encoded"],
            )
            for ref, img in loaded
        ],
        neighbours=neighbours,
        before=before,
        audio_b64=audio,
    )
    raw, model = await studio_intake._call_json(CREATIVE_QC_AGENT_ID, prompt, "studio creative qc")
    review = rules.parse_review(str(shot["id"]), raw, model=model)
    sent = [str((ref.get("metadata") or {}).get("subject") or "") for ref, _ in loaded]
    review.leave_out = [name for name in sent if name and name in review.leave_out]
    sound = sampled.get("measurements") or {}
    take = await _take_for(settings, production_id, str(shot["id"]), str(clip["asset_id"]))
    if take is not None:
        notes = "; ".join(review.issues) or review.verdict
        await asyncio.to_thread(
            functools.partial(
                storage_takes.update_take,
                settings,
                production_id,
                take["take_id"],
                score=review.overall,
                review_notes=f"QC {review.verdict}: {notes}"[:1000],
            )
        )
    await asyncio.to_thread(
        storage_shots.merge_shot_metadata,
        settings,
        production_id,
        str(shot["id"]),
        {
            "qc": {
                **review.to_dict(),
                "asset_id": clip["asset_id"],
                "has_audio": sound.get("has_audio"),
                "at": datetime.now(UTC).isoformat(),
            }
        },
    )
    return review

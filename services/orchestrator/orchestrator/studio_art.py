"""studio_art.py: the Art Reviewer looks at a stored reference image."""

from __future__ import annotations

import asyncio
import base64
from datetime import UTC, datetime
from typing import Any

from . import storage_assets, studio_intake, studio_media, work_pools
from .llm_delegation.config import thinking
from .studio import art
from .studio.brief import ProductionBrief
from .studio.shoot import ReferenceJob

ART_REVIEWER_AGENT_ID = "STUDIO-10-ART-REVIEWER"


async def review_reference(
    settings: Any,
    production_id: str,
    job: ReferenceJob,
    asset: dict[str, Any],
    brief: ProductionBrief,
) -> dict[str, Any]:
    """Review one new reference and record the verdict on it.

    An image no model can look at stays ``unreviewed`` and is used: Creative QC still
    compares every shot with it, and holds the run when it cannot review.
    """
    uri = str(asset.get("uri") or "")
    raw: Any = None
    model = ""
    if uri.startswith("s3://"):
        try:
            data = await work_pools.media(studio_media.load_bytes, settings, uri)
        except Exception:
            data = b""
        if data:
            prompt = art.build_review_prompt(
                job,
                brief,
                mime=str(asset.get("mime_type") or "image/png"),
                b64=base64.b64encode(data).decode("ascii"),
            )
            # At the high level one picture took over three minutes to review.
            with thinking("medium"):
                raw, model = await studio_intake._call_json(
                    ART_REVIEWER_AGENT_ID, prompt, "studio art review"
                )
    review = {**art.parse_review(raw, model=model), "at": datetime.now(UTC).isoformat()}
    await mark(settings, production_id, asset, review)
    return review


async def mark(
    settings: Any, production_id: str, asset: dict[str, Any], review: dict[str, Any]
) -> None:
    """Record a review on the reference, in storage and on the row in hand."""
    await asyncio.to_thread(
        storage_assets.merge_asset_metadata,
        settings,
        production_id,
        str(asset["asset_id"]),
        {"art_review": review},
    )
    asset["metadata"] = {**(asset.get("metadata") or {}), "art_review": review}

"""studio_frames.py: how a shot ends, as one picture.

The shot after it is filmed from this picture, and Creative QC lays the two side by side.
"""

from __future__ import annotations

import base64
import logging
from collections.abc import Mapping
from typing import Any, Final

from . import render_client, studio_media, work_pools
from .studio import edit

LOGGER = logging.getLogger(__name__)

# Large enough for the video model to see faces and marks.
FRAME_WIDTH: Final[int] = 1280


async def last_frame(
    settings: Any,
    clip: Mapping[str, Any],
    shot: Mapping[str, Any],
    client: render_client.RenderClient | None = None,
) -> dict[str, Any] | None:
    """The last picture of the clip that the cut shows; None when it can't be had now."""
    if not str(clip.get("uri") or "").startswith("s3://"):
        return None
    made = float(clip.get("duration_s") or 0)
    shown = float(shot.get("duration_s") or 0) or made
    try:
        data = await work_pools.media(studio_media.load_bytes, settings, str(clip["uri"]))
        sampled = await (client or render_client.default_client()).keyframes(
            {
                "name": edit.input_name(str(clip["asset_id"]), str(clip["uri"])),
                "data": base64.b64encode(data).decode("ascii"),
                "count": 1,
                "at_s": [min(shown, made) if made else shown],
                "max_width": FRAME_WIDTH,
            }
        )
    except Exception:
        # The next shot is filmed or judged without it, as before.
        LOGGER.info("no last picture of clip %s", clip.get("asset_id"), exc_info=True)
        return None
    frames = sampled.get("frames") or []
    return dict(frames[0]) if frames else None

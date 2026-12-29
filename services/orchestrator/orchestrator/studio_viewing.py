"""studio_viewing.py: any agent can watch what was filmed, when its job needs it.

Every agent that works on a production with clips is told which shots, and which draft or
finished cut, it can watch. It asks by answering ``{"watch": ["s3"]}`` instead of doing its
task; the task then comes back with those videos and frames of them, once. Watching costs a second
model call, so nobody gets the videos unasked, and a role whose task already holds pictures
(Creative QC, the Mix Reviewer) is not offered any.

Nothing here can stop a job: without a render worker, or when a video can't be read, the role
does its task from the text.
"""

from __future__ import annotations

import asyncio
import base64
import logging
from dataclasses import dataclass
from typing import Any, Final

from . import render_client, storage_assets, studio_media, work_pools
from .settings import load_settings
from .studio import activity, edit
from .studio.final_review import MAX_MASTER_BYTES
from .studio.qc import image_block
from .studio.storage_policy import DRAFT_ROLE
from .studio.watching import video_block

LOGGER = logging.getLogger(__name__)

MAX_VIDEOS: Final[int] = 4
SHOT_FRAMES: Final[int] = 3
FILM_FRAMES: Final[int] = 12
_HAS_PICTURES: Final[str] = "[data:"
DRAFT, FILM = "draft", "film"


@dataclass(frozen=True, slots=True)
class Videos:
    """What there is to watch: the name an agent asks by, and the asset."""

    by_name: dict[str, dict[str, Any]]

    def offer(self) -> str:
        return (
            "You can watch what was filmed. Only if you can't do this task well without seeing "
            f'it, answer just {{"watch": [up to {MAX_VIDEOS} names]}}; the task then comes back '
            f"with frames. Names: {', '.join(self.by_name)}."
        )

    def asked(self, answer: Any) -> list[str]:
        """The videos an answer asks for; empty when it is an answer to the task."""
        if not isinstance(answer, dict) or set(answer) != {"watch"}:
            return []
        names = answer["watch"] if isinstance(answer["watch"], list) else []
        return [n for n in dict.fromkeys(str(n) for n in names) if n in self.by_name][:MAX_VIDEOS]


def _newest_first(assets: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The newest clip of every shot, the newest draft and the newest master."""
    found: dict[str, dict[str, Any]] = {}
    for asset in assets:
        if not str(asset.get("uri") or "").startswith("s3://"):
            continue
        if (asset.get("metadata") or {}).get("language"):
            continue  # the film as it was made, not a dubbed one
        if asset.get("kind") == "master":
            found.setdefault(FILM, asset)
        elif asset.get("role") == DRAFT_ROLE:
            found.setdefault(DRAFT, asset)
        elif asset.get("role") == "clip" and asset.get("shot_id"):
            found.setdefault(str(asset["shot_id"]), asset)
    return found


async def videos_for(prompt: str) -> Videos | None:
    """What the current production has to watch; None when there is nothing to offer."""
    production_id = activity.current_production.get()
    if not production_id or _HAS_PICTURES in prompt:
        return None
    try:
        render_client.default_client()
        settings = load_settings()
        clips, masters = await asyncio.gather(
            *(
                asyncio.to_thread(
                    storage_assets.list_assets, settings, production_id, kind=kind, limit=None
                )
                for kind in ("video", "master")
            )
        )
    except render_client.RenderUnavailable:
        return None
    except Exception:
        LOGGER.warning("the videos of %s could not be listed", production_id, exc_info=True)
        return None
    found = _newest_first([*clips, *masters])
    return Videos(found) if found else None


async def with_frames(
    prompt: str, videos: Videos, names: list[str], *, watches: bool = False
) -> str:
    """The task again, with the videos that were asked for.

    ``watches``: the model takes video. Another one is shown frames only.
    """
    shown: list[str] = []
    for name in names:
        try:
            shown += await _frames(name, videos.by_name[name], watches)
        except Exception:
            LOGGER.warning("video %s could not be shown to an agent", name, exc_info=True)
            shown.append(f"({name} could not be read; do the task without it.)")
    # The task stays last, so its answer format is what the model reads last.
    return "\n".join(["What you asked to watch:", *shown, "", prompt])


async def _frames(name: str, asset: dict[str, Any], watches: bool) -> list[str]:
    if int((asset.get("metadata") or {}).get("bytes") or 0) > MAX_MASTER_BYTES:
        return [f"({name} is too long to show; do the task without it.)"]
    uri = str(asset["uri"])
    data = await work_pools.media(studio_media.load_bytes, load_settings(), uri)
    sampled = await render_client.default_client().keyframes(
        {
            "name": edit.input_name(str(asset["asset_id"]), uri),
            "data": base64.b64encode(data).decode("ascii"),
            "count": FILM_FRAMES if name in {DRAFT, FILM} else SHOT_FRAMES,
            "video": watches,
        }
    )
    video = video_block(name, sampled)
    pictures = [
        image_block(
            f"{name} at {frame.get('at_s', 0)}s",
            str(frame.get("mime_type") or "image/jpeg"),
            str(frame.get("b64") or ""),
        )
        for frame in sampled.get("frames") or []
    ]
    return [video, *pictures] if video else pictures

"""studio_comic.py: plans the shots as comic panels and puts together the order for each page.

Rules and prompts are in ``studio/comic.py``. The pictures are bought by the storyboard route,
one job for each page.
"""

from __future__ import annotations

import asyncio
import functools
import itertools
from collections.abc import Mapping, Sequence
from typing import Any, Final

from . import storage_assets, storage_shots, studio_generation, studio_intake, studio_references
from .studio import art, comic, progress
from .studio import shoot as plan
from .studio.brief import ProductionBrief
from .studio.direction import directed_brief
from .studio.media_providers import MediaKind, MediaRequest

STORYBOARD_AGENT_ID: Final[str] = "STUDIO-13-STORYBOARD"


def calls_for(shots: Sequence[Mapping[str, Any]], wanted: Sequence[str]) -> int:
    """How many model calls planning the panels of ``wanted`` takes."""
    chosen = set(wanted)
    missing = sum(1 for s in shots if s["id"] in chosen and not comic.panels_of(s))
    return -(-missing // comic.SHOTS_PER_CALL)


async def plan_panels(
    settings: Any,
    production_id: str,
    brief: ProductionBrief,
    shots: list[dict[str, Any]],
    wanted: Sequence[str],
    vault: dict[str, str],
) -> None:
    """Plan the panels of the ``wanted`` shots that have none, and keep them on the shots.

    ``shots`` is the whole film in order. A shot the artist gave no answer for stays without.
    """
    chosen = set(wanted)
    missing = [s["id"] for s in shots if s["id"] in chosen and not comic.panels_of(s)]
    by_id = {s["id"]: s for s in shots}
    for start in range(0, len(missing), comic.SHOTS_PER_CALL):
        batch = missing[start : start + comic.SHOTS_PER_CALL]
        raw, _model = await studio_generation.with_vault(
            vault,
            functools.partial(
                studio_intake._call_json,
                STORYBOARD_AGENT_ID,
                comic.build_prompt(brief, shots, batch),
                progress.PANELS,
            ),
        )
        for shot_id, answer in comic.parse_answer(raw, batch).items():
            planned = comic.without_kept(answer, by_id[shot_id])
            await asyncio.to_thread(
                storage_shots.merge_shot_metadata, settings, production_id, shot_id, planned
            )
            by_id[shot_id]["metadata"] = {**(by_id[shot_id].get("metadata") or {}), **planned}


class Pages:
    """The orders for the pages of one run. Each is drawn from the pictures there are."""

    def __init__(
        self, settings: Any, production: dict[str, Any], shots: list[dict[str, Any]]
    ) -> None:
        self._settings = settings
        self._production_id: str = production["production_id"]
        self._brief = directed_brief(production)
        self._aspect = plan.aspect_ratio(production)
        self._shots = {s["id"]: s for s in shots}
        self._before = {
            after["id"]: before["id"]
            for before, after in itertools.pairwise(shots)
            if before.get("scene_id") == after.get("scene_id")
        }

    def _page_before(
        self, shot_id: str, number: int, frames: Mapping[str, Mapping[str, Any]]
    ) -> str:
        """The picture of the page that this one goes on from; "" when there is none."""
        if number == 0:
            shot_id = self._before.get(shot_id, "")  # its last page
        pages = (frames.get(shot_id, {}).get("comic") or {}).get("pages") or []
        return str(pages[number - 1].get("asset_id") or "") if pages else ""

    async def order(
        self, shot_id: str, number: int, frames: Mapping[str, Mapping[str, Any]]
    ) -> MediaRequest:
        """The order for page ``number`` of a shot, counted from 0. ``frames`` are the
        storyboard's frames by shot, with what was drawn until now."""
        shot = self._shots[shot_id]
        images = await asyncio.to_thread(
            functools.partial(
                storage_assets.list_assets,
                self._settings,
                self._production_id,
                kind="image",
                limit=None,
            )
        )
        by_id = {a["asset_id"]: a for a in images}
        shown = [
            (asset, self._subject_words(asset))
            for asset in plan.shot_references(shot, studio_references.existing_references(images))
        ]
        sample = next(
            (a for a in images if a.get("role") == plan.STYLE_REF_ROLE and not art.is_replaced(a)),
            None,
        )
        single = by_id.get(str(frames[shot_id].get("asset_id")))
        earlier = by_id.get(self._page_before(shot_id, number, frames))
        panels = frames[shot_id]["comic"]["pages"][number]["panels"]
        for asset, words in (
            (sample, "only the look to follow; copy nothing that is in it"),
            (single, "this shot as one picture; keep its characters, costumes and place"),
            (earlier, "the comic page before this one; go on from it with the same characters"),
        ):
            if asset is not None:
                shown.append((asset, words))
        words_of = {asset["asset_id"]: words for asset, words in shown}
        loaded = await asyncio.to_thread(
            studio_references.loaded_references, self._settings, [asset for asset, _ in shown]
        )
        prompt = comic.page_prompt(shot, panels, self._brief, self._aspect)
        if loaded:
            prompt += ". " + ". ".join(
                f"Attached picture {number} shows {words_of[asset['asset_id']]}"
                for number, (asset, _image) in enumerate(loaded, start=1)
            )
        return MediaRequest(
            kind=MediaKind.IMAGE,
            prompt=prompt,
            aspect_ratio=comic.page_aspect(panels, self._aspect),
            options={"reference_images": [image for _asset, image in loaded]} if loaded else {},
        )

    @staticmethod
    def _subject_words(asset: Mapping[str, Any]) -> str:
        kind, _, name = str((asset.get("metadata") or {}).get("subject") or "").partition(":")
        return f"the {kind} {name.replace('-', ' ')}, which stays the same"

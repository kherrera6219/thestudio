"""The timeline a person edits: order, trims, takes, transitions and the music's level. Pure.

``edit.build_cut`` makes the cut from the shot plan; ``apply`` changes it the way the person
left the timeline. What is saved stays true to the film: a shot that was filmed again or
changed by notes since then plays as the studio cut it, and a new shot stands in its place.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Final

from .cost import Rates, billed_clip_seconds
from .edit import Cut, CutItem
from .production_records import ProductionError

TRANSITIONS: Final[tuple[str, ...]] = ("cut", "fade", "black")
MIN_S: Final[float] = 0.5
MAX_STILL_S: Final[float] = 15.0
DEFAULT_ENTER_S: Final[float] = 0.5
MAX_ENTER_S: Final[float] = 2.0
MAX_LEVEL_DB: Final[float] = 12.0
# The longest clip Omni takes to change (Gemini API documentation, checked 2026-12-28).
MAX_REPAIR_S: Final[float] = 10.0
# Clip lengths are measured to the frame, so a trim may ask for this much more.
_SLACK_S: Final[float] = 0.05


@dataclass(frozen=True, slots=True)
class Music:
    """How loud the score is: ``level_db`` moves it, ``duck`` lowers it while somebody speaks."""

    level_db: float = 0.0
    duck: bool = True


def music_of(saved: Any) -> Music:
    raw = saved.get("music") if isinstance(saved, Mapping) else None
    if not isinstance(raw, Mapping):
        return Music()
    return Music(float(raw.get("level_db") or 0), raw.get("duck") is not False)


def _shots(plan: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    return {str(s.get("id")): s for scene in plan for s in scene.get("shots") or []}


def _groups(plan: Sequence[Mapping[str, Any]]) -> dict[str, tuple[str, str]]:
    """Shot -> its act and chapter. Shots stay inside them, because both are screened."""
    return {
        str(shot.get("id")): (str(scene.get("act") or ""), str(scene.get("chapter") or ""))
        for scene in plan
        for shot in scene.get("shots") or []
    }


def _clips(assets: Sequence[Mapping[str, Any]]) -> dict[str, list[Mapping[str, Any]]]:
    """Every filmed take of a shot that can still be shown, oldest first."""
    found: dict[str, list[Mapping[str, Any]]] = {}
    for asset in sorted(assets, key=lambda a: str(a.get("created_at") or "")):
        filmed = asset.get("kind") == "video" and asset.get("role") == "clip"
        if filmed and asset.get("shot_id") and str(asset.get("uri") or "").startswith("s3://"):
            found.setdefault(str(asset["shot_id"]), []).append(asset)
    return found


def _later(moment: Any, saved_at: Any) -> bool:
    try:
        return datetime.fromisoformat(str(moment)) > datetime.fromisoformat(str(saved_at))
    except TypeError, ValueError:
        return False


def _outdated(
    shot: Mapping[str, Any] | None, clips: Sequence[Mapping[str, Any]], saved_at: Any
) -> bool:
    """The shot was filmed again, or its words or length changed, after the timeline was saved."""
    revisions = ((shot or {}).get("metadata") or {}).get("revisions") or []
    return any(_later(r.get("at"), saved_at) for r in revisions if isinstance(r, Mapping)) or any(
        _later(c.get("created_at"), saved_at) for c in clips
    )


def _in_order(cut: Cut, wanted: Sequence[str], plan: Sequence[Mapping[str, Any]]) -> list[CutItem]:
    """The items as ``wanted`` lists them. One it does not name follows the shot before it."""
    by_id = {item.shot_id: item for item in cut.items}
    order = [sid for sid in dict.fromkeys(wanted) if sid in by_id]
    before = ""
    for item in cut.items:
        if item.shot_id not in order:
            order.insert(order.index(before) + 1 if before else 0, item.shot_id)
        before = item.shot_id
    groups = _groups(plan)
    rank = {group: n for n, group in enumerate(dict.fromkeys(groups.values()))}
    return [by_id[sid] for sid in sorted(order, key=lambda s: rank.get(groups.get(s, ("", "")), 0))]


def _edited(item: CutItem, edit: Mapping[str, Any], clips: Sequence[Mapping[str, Any]]) -> CutItem:
    take = next((c for c in clips if c.get("asset_id") == edit.get("asset_id")), None)
    if take is not None:
        item = replace(item, asset_id=str(take["asset_id"]), uri=str(take["uri"]), still=False)
    length = _length(item, clips)
    start = 0.0 if item.still else min(float(edit.get("in_s") or 0), max(0.0, length - MIN_S))
    seconds = min(float(edit.get("duration_s") or item.duration_s), length - start)
    return replace(
        item,
        in_s=round(start, 3),
        duration_s=round(max(MIN_S, seconds), 3),
        enter=str(edit.get("enter") or "cut"),
        enter_s=float(edit.get("enter_s") or DEFAULT_ENTER_S),
    )


def _length(item: CutItem, clips: Sequence[Mapping[str, Any]]) -> float:
    """How much footage there is. A still picture stays as long as it is asked to."""
    if item.still:
        return MAX_STILL_S
    clip = next((c for c in clips if c.get("asset_id") == item.asset_id), None)
    return float((clip or {}).get("duration_s") or 0) or item.duration_s


def apply(
    cut: Cut, saved: Any, plan: Sequence[Mapping[str, Any]], assets: Sequence[Mapping[str, Any]]
) -> Cut:
    """The studio's ``cut`` with the person's timeline on it."""
    if not isinstance(saved, Mapping) or not saved.get("items"):
        return cut
    edits = {str(e.get("shot_id")): e for e in saved["items"]}
    shots, clips = _shots(plan), _clips(assets)
    items = []
    for item in _in_order(cut, list(edits), plan):
        filmed = clips.get(item.shot_id, [])
        edit = edits.get(item.shot_id)
        if edit is None or _outdated(shots.get(item.shot_id), filmed, saved.get("at")):
            items.append(item)
        else:
            items.append(_edited(item, edit, filmed))
    return Cut(items=items, gaps=cut.gaps)


def check(
    wanted: Sequence[Mapping[str, Any]],
    cut: Cut,
    plan: Sequence[Mapping[str, Any]],
    assets: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """The timeline a person sends, as it is saved. Raises when it can't be cut that way."""
    order = [str(w.get("shot_id")) for w in wanted]
    items = {item.shot_id: item for item in cut.items}
    if sorted(order) != sorted(items):
        raise ProductionError("the film has changed since you opened it; load the timeline again")
    groups = _groups(plan)
    rank = {group: n for n, group in enumerate(dict.fromkeys(groups.values()))}
    parts = [rank[groups[sid]] for sid in order]
    if parts != sorted(parts):
        raise ProductionError("a shot stays inside its act and chapter")
    clips = _clips(assets)
    saved = []
    for number, raw in enumerate(wanted, start=1):
        sid = str(raw["shot_id"])
        item, filmed = items[sid], clips.get(sid, [])
        if (asset_id := raw.get("asset_id")) and asset_id != item.asset_id:
            take = next((c for c in filmed if c.get("asset_id") == asset_id), None)
            if take is None:
                raise ProductionError(f"shot {number}: that take is not there any more")
            item = replace(item, asset_id=str(asset_id), uri=str(take["uri"]), still=False)
        start, seconds = round(float(raw.get("in_s") or 0), 3), round(float(raw["duration_s"]), 3)
        length = _length(item, filmed)
        if seconds < MIN_S or start < 0 or start + seconds > length + _SLACK_S:
            raise ProductionError(
                f"shot {number} has {length:g} seconds of picture; it can start and end only "
                f"inside them, and lasts {MIN_S:g} seconds or more"
            )
        saved.append(
            {
                "shot_id": sid,
                "asset_id": item.asset_id,
                "in_s": start,
                "duration_s": seconds,
                "enter": str(raw.get("enter") or "cut"),
                "enter_s": float(raw.get("enter_s") or DEFAULT_ENTER_S),
            }
        )
    return saved


def warnings(cut: Cut, voice: Sequence[Mapping[str, Any]]) -> list[str]:
    """Spoken lines that a trim no longer leaves room for."""
    spoken = {
        str(v.get("shot_id")): float(v.get("duration_s") or 0)
        for v in voice
        if v.get("kind") == "voice"
    }
    found = []
    for number, item in enumerate(cut.items, start=1):
        over = spoken.get(item.shot_id, 0) - item.duration_s
        if over > 0.3:
            where = "past the end of the film" if number == len(cut.items) else "into the next shot"
            found.append(f"The line spoken over shot {number} runs {over:.1f} s {where}.")
    return found


def repair_price(length_s: float, rates: Rates) -> float | None:
    """What changing a clip costs: as much as filming its seconds. None: it is too long."""
    if not 0 < length_s <= MAX_REPAIR_S:
        return None
    return round(billed_clip_seconds(length_s) * rates.video_per_second, 4)


def describe(
    cut: Cut,
    plan: Sequence[Mapping[str, Any]],
    assets: Sequence[Mapping[str, Any]],
    *,
    repair_usd: Callable[[float], float | None] = lambda _length: None,
) -> list[dict[str, Any]]:
    """The timeline as a person sees and edits it. ``repair_usd``: what changing a clip costs."""
    shots, clips, groups = _shots(plan), _clips(assets), _groups(plan)
    rows = []
    for item in cut.items:
        filmed = clips.get(item.shot_id, [])
        act, chapter = groups.get(item.shot_id, ("", ""))
        rows.append(
            {
                "shot_id": item.shot_id,
                "asset_id": item.asset_id,
                "description": str((shots.get(item.shot_id) or {}).get("description") or ""),
                "spoken": item.dialogue,
                "part": " / ".join(p for p in (act, chapter) if p),
                "still": item.still,
                "length_s": round(_length(item, filmed), 3),
                "in_s": item.in_s,
                "duration_s": item.duration_s,
                "enter": item.enter,
                "enter_s": item.enter_s or DEFAULT_ENTER_S,
                "repair_usd": None if item.still else repair_usd(_length(item, filmed)),
                "takes": [
                    {"asset_id": str(c["asset_id"]), "length_s": float(c.get("duration_s") or 0)}
                    for c in filmed
                ],
            }
        )
    return rows

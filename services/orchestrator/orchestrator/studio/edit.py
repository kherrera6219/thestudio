"""The edit: from a shot plan and its assets to render specs (build-out PR 7).

Pure. ``studio_render.py`` loads the rows and bytes, this module decides the
cut, the captions and one render spec per master, and checks the measured
masters against the platform specs.
"""

from __future__ import annotations

import textwrap
from dataclasses import dataclass, field
from typing import Any

from .platform_specs import PlatformSpec, check_master, get_platform_spec
from .routing import is_vfx
from .shoot import left_out
from .shots import slug

CAPTION_LINE_CHARS = 42
CAPTION_MAX_LINES = 2
DEFAULT_PLATFORMS = ("youtube_shorts",)
RENDERABLE_STATUSES = frozenset({"in_production", "in_review"})


@dataclass(frozen=True, slots=True)
class CutItem:
    shot_id: str
    asset_id: str
    uri: str
    duration_s: float
    still: bool = False
    dialogue: str = ""
    # Shots with the same value (one scene, one place) are color matched to each other.
    look_group: str = ""


@dataclass(slots=True)
class Cut:
    items: list[CutItem] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)

    @property
    def duration_s(self) -> float:
        return round(sum(i.duration_s for i in self.items), 3)


def _latest(assets: list[dict[str, Any]]) -> dict[str, Any] | None:
    return max(assets, key=lambda a: str(a.get("created_at") or ""), default=None)


def build_cut(
    plan: list[dict[str, Any]],
    assets: list[dict[str, Any]],
    *,
    selected_assets: dict[str, str] | None = None,
) -> Cut:
    """Order one clip per shot. A shot with no clip falls back to its storyboard
    frame as a still; a shot with neither is a gap. A shot the user left out is neither.

    ``selected_assets`` maps shot id to the asset of its selected take, which
    wins over the newest clip.
    """
    selected_assets = selected_assets or {}
    by_id = {a["asset_id"]: a for a in assets}
    clips: dict[str, list[dict[str, Any]]] = {}
    frames: dict[str, list[dict[str, Any]]] = {}
    for asset in assets:
        shot = asset.get("shot_id")
        if not shot or not str(asset.get("uri") or "").startswith("s3://"):
            continue
        if asset.get("kind") == "video" and asset.get("role") == "clip":
            clips.setdefault(shot, []).append(asset)
        elif asset.get("kind") == "image" and asset.get("role") == "storyboard":
            frames.setdefault(shot, []).append(asset)
    cut = Cut()
    for scene in plan:
        for shot in scene.get("shots") or []:
            sid = str(shot.get("id"))
            if left_out(shot):
                continue
            if shot.get("status") == "rejected":
                cut.gaps.append(sid)
                continue
            chosen = by_id.get(selected_assets.get(sid, ""))
            if chosen is not None and not str(chosen.get("uri") or "").startswith("s3://"):
                chosen = None
            chosen = chosen or _latest(clips.get(sid, []))
            still = False
            if chosen is None:
                chosen = _latest(frames.get(sid, []))
                still = chosen is not None
            if chosen is None:
                cut.gaps.append(sid)
                continue
            planned = (
                float(shot.get("duration_s") or 0) or float(chosen.get("duration_s") or 0) or 3.0
            )
            available = float(chosen.get("duration_s") or 0)
            duration = min(planned, available) if (available and not still) else planned
            cut.items.append(
                CutItem(
                    shot_id=sid,
                    asset_id=str(chosen["asset_id"]),
                    uri=str(chosen["uri"]),
                    duration_s=round(max(0.5, duration), 3),
                    still=still,
                    # Captions carry whatever is spoken: on-screen dialogue or the narrator.
                    dialogue=str(shot.get("dialogue") or shot.get("narration") or "").strip(),
                    look_group=_look_group(scene, shot),
                )
            )
    return cut


def _look_group(scene: dict[str, Any], shot: dict[str, Any]) -> str:
    """One scene in one place. Effects shots may flash on purpose, so they stand alone."""
    location = str(shot.get("location") or "").strip()
    if is_vfx(shot) or not location:
        return ""
    return f"{slug(str(scene.get('id') or ''))}.{slug(location)}"[:80]


def caption_cues(cut: Cut) -> list[dict[str, Any]]:
    """One caption cue per spoken shot, wrapped to two lines, split if longer."""
    cues: list[dict[str, Any]] = []
    clock = 0.0
    for item in cut.items:
        if item.dialogue:
            lines = textwrap.wrap(item.dialogue, CAPTION_LINE_CHARS) or [item.dialogue]
            chunks = [
                "\n".join(lines[i : i + CAPTION_MAX_LINES])
                for i in range(0, len(lines), CAPTION_MAX_LINES)
            ]
            span = item.duration_s / len(chunks)
            for n, chunk in enumerate(chunks):
                start = clock + n * span
                cues.append(
                    {
                        "start_s": round(start, 3),
                        "end_s": round(start + span - 0.05, 3),
                        "text": chunk,
                    }
                )
        clock += item.duration_s
    return cues


def masters_for(platforms: list[str] | tuple[str, ...]) -> list[PlatformSpec]:
    """One master per distinct shape: the first platform asking for each one leads."""
    chosen: dict[tuple[int, int, int], PlatformSpec] = {}
    for key in platforms or DEFAULT_PLATFORMS:
        try:
            spec = get_platform_spec(key)
        except KeyError:
            continue
        chosen.setdefault((spec.width, spec.height, spec.fps), spec)
    if not chosen:
        spec = get_platform_spec(DEFAULT_PLATFORMS[0])
        chosen[(spec.width, spec.height, spec.fps)] = spec
    return list(chosen.values())


def input_name(asset_id: str, uri: str) -> str:
    """A safe file name for an asset inside the render job."""
    ext = uri.rsplit(".", 1)[-1].lower() if "." in uri.rsplit("/", 1)[-1] else "bin"
    ext = ext if ext.isalnum() and len(ext) <= 5 else "bin"
    stem = "".join(ch for ch in asset_id if ch.isalnum() or ch in "-_")[:60] or "asset"
    return f"{stem}.{ext}"


def render_spec(
    cut: Cut,
    platform: PlatformSpec,
    *,
    cues: list[dict[str, Any]],
    music: dict[str, Any] | None = None,
    voice: list[dict[str, Any]] | None = None,
    color_match: bool = False,
) -> dict[str, Any]:
    """The JSON spec the render worker takes for one master."""
    starts: dict[str, float] = {}
    clock = 0.0
    for item in cut.items:
        starts[item.shot_id] = clock
        clock += item.duration_s
    spec: dict[str, Any] = {
        "width": platform.width,
        "height": platform.height,
        "fps": platform.fps,
        "target_lufs": platform.target_lufs,
        "clips": [
            {
                "name": input_name(i.asset_id, i.uri),
                "duration_s": i.duration_s,
                "still": i.still,
                **({"look_group": i.look_group} if color_match and i.look_group else {}),
            }
            for i in cut.items
        ],
        "captions": cues,
        "burn_captions": bool(platform.captions_required and cues),
    }
    if platform.max_duration_s:
        spec["max_duration_s"] = float(platform.max_duration_s)
    narrated = any(
        v.get("kind") == "voice" and v.get("role") == "narration" and v.get("shot_id") in starts
        for v in (voice or [])
    )
    if music:
        # The score sits lower still under a narrator, so every word stays clear.
        spec["music"] = {
            "name": input_name(music["asset_id"], music["uri"]),
            "gain_db": -22 if narrated else -16,
        }
    lines = [
        {
            "name": input_name(v["asset_id"], v["uri"]),
            "start_s": round(starts[v["shot_id"]], 3),
            # Sound effects sit under the picture's own sound and any dialogue.
            **({"gain_db": _gain(v)} if v.get("kind") == "sfx" else {}),
        }
        for v in (voice or [])
        if v.get("shot_id") in starts
    ]
    if lines:
        spec["voice"] = lines
    return spec


def _gain(asset: dict[str, Any]) -> float:
    try:
        return float((asset.get("metadata") or {}).get("gain_db", -8.0))
    except TypeError, ValueError:
        return -8.0


def technical_check(
    platform: PlatformSpec, measurements: dict[str, Any], *, captioned: bool
) -> list[str]:
    """Problems with a rendered master, measured by the worker; empty means it passes."""
    issues = check_master(
        platform.key,
        width=int(measurements.get("width") or 0),
        height=int(measurements.get("height") or 0),
        duration_s=float(measurements.get("duration_s") or 0),
        fps=measurements.get("fps"),
        integrated_lufs=measurements.get("integrated_lufs"),
        has_captions=captioned,
    )
    if not measurements.get("has_audio"):
        issues.append(f"{platform.label}: no audio track")
    peak = measurements.get("true_peak_db")
    if peak is not None and float(peak) > -1.0:
        issues.append(f"{platform.label}: peak {float(peak):.1f} dBFS, above -1.0")
    return issues


def review_decision(status: str, decision: str) -> str:
    """The production status a screening decision moves to."""
    if status != "in_review":
        raise ValueError("only a production in review can be approved or sent back")
    if decision == "approve":
        return "delivered"
    if decision == "changes":
        return "in_production"
    raise ValueError("decision must be approve or changes")

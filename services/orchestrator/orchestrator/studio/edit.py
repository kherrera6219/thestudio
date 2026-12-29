"""The edit: from a shot plan and its assets to render specs (build-out PR 7).

Pure. ``studio_render.py`` loads the rows and bytes, this module decides the
cut, the captions and one render spec per master, and checks the measured
masters against the platform specs.
"""

from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass, field
from typing import Any

from .platform_specs import PlatformSpec, check_master, get_platform_spec
from .routing import is_vfx
from .shoot import left_out
from .shots import slug
from .spotting import BACKGROUND, MOMENT

CAPTION_LINE_CHARS = 42
CAPTION_MAX_LINES = 2
# Netflix allows 20 characters a second for adults and 5/6 to 7 seconds on screen.
CAPTION_CHARS_PER_S = 17.0
CAPTION_TOO_FAST_CHARS_PER_S = 20.0
CAPTION_MIN_S = 0.85
CAPTION_MAX_S = 7.0
DEFAULT_PLATFORMS = ("youtube_shorts",)
# The score's level: on its own, under a narrator when it keeps one level, and while a line
# is spoken.
MUSIC_DB = -16.0
MUSIC_NARRATED_DB = -22.0
MUSIC_SPEECH_DB = -24.0
MUSIC_BREATH_S = 1.5
RENDERABLE_STATUSES = frozenset({"in_production", "in_review"})


@dataclass(frozen=True, slots=True)
class CaptionStyle:
    """How much of a language fits in a row, and how fast people read it."""

    line_chars: int = CAPTION_LINE_CHARS
    chars_per_s: float = CAPTION_CHARS_PER_S


PLAIN_CAPTIONS = CaptionStyle()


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
    # Where the clip starts, and how the picture comes in (``timeline.TRANSITIONS``).
    in_s: float = 0.0
    enter: str = "cut"
    enter_s: float = 0.0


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
    with_rejected: bool = False,
) -> Cut:
    """Order one clip per shot. A shot with no clip falls back to its storyboard
    frame as a still; a shot with neither is a gap. A shot the user left out is neither.

    ``selected_assets`` maps shot id to the asset of its selected take, which
    wins over the newest clip. ``with_rejected`` keeps the clips that failed review, for a
    draft; without it their shots are gaps.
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
            if shot.get("status") == "rejected" and not with_rejected:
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


def _caption_blocks(text: str, width: int = CAPTION_LINE_CHARS) -> list[str]:
    """The line as captions of at most two rows, broken after a sentence where it can be."""
    lines = textwrap.wrap(text, width) or [text]
    if len(lines) <= CAPTION_MAX_LINES:
        return ["\n".join(lines)]
    blocks: list[str] = []
    current = ""
    for sentence in re.split(r"(?<=[.!?…])\s+", text):
        joined = f"{current} {sentence}".strip()
        if current and len(textwrap.wrap(joined, width)) > CAPTION_MAX_LINES:
            blocks.append(current)
            joined = sentence
        current = joined
    blocks.append(current)
    rows = [textwrap.wrap(b, width) for b in blocks]
    return [
        "\n".join(lines[i : i + CAPTION_MAX_LINES])
        for lines in rows
        for i in range(0, len(lines), CAPTION_MAX_LINES)
    ]


def caption_cues(cut: Cut, style: CaptionStyle = PLAIN_CAPTIONS) -> list[dict[str, Any]]:
    """Captions for every spoken shot, each on screen long enough to read.

    A caption gets time in proportion to its length. A line too long for its own shot
    stays up into the next shots, as far as the next line that is spoken.
    """
    cues: list[dict[str, Any]] = []
    starts: list[float] = []
    clock = 0.0
    for item in cut.items:
        starts.append(clock)
        clock += item.duration_s
    spoken = [n for n, item in enumerate(cut.items) if item.dialogue.strip()]
    for at, n in enumerate(spoken):
        blocks = _caption_blocks(" ".join(cut.items[n].dialogue.split()), style.line_chars)
        needed = [max(CAPTION_MIN_S, len(b) / style.chars_per_s) for b in blocks]
        limit = starts[spoken[at + 1]] if at + 1 < len(spoken) else clock
        span = min(max(cut.items[n].duration_s, sum(needed)), limit - starts[n])
        start = starts[n]
        for block, seconds in zip(blocks, needed, strict=True):
            end = start + span * seconds / sum(needed)
            cues.append(
                {
                    "start_s": round(start, 3),
                    "end_s": round(min(end - 0.05, start + CAPTION_MAX_S), 3),
                    "text": block,
                }
            )
            start = end
    return cues


def hard_to_read(cues: list[dict[str, Any]], style: CaptionStyle = PLAIN_CAPTIONS) -> list[str]:
    """Captions that go by faster than most people can read."""
    too_fast = style.chars_per_s * CAPTION_TOO_FAST_CHARS_PER_S / CAPTION_CHARS_PER_S
    return [
        str(c["text"]).replace("\n", " ")
        for c in cues
        if len(str(c["text"])) > (c["end_s"] - c["start_s"]) * too_fast
    ]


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
    music_level_db: float = 0.0,
    duck: bool = True,
) -> dict[str, Any]:
    """The JSON spec the render worker takes for one master.

    The score plays lower while somebody speaks; without ``duck`` it keeps one level.
    """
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
                **({"in_s": i.in_s} if i.in_s else {}),
                **({"enter": i.enter, "enter_s": i.enter_s} if i.enter != "cut" else {}),
            }
            for i in cut.items
        ],
        "captions": cues,
        "burn_captions": bool(platform.captions_required and cues),
    }
    if platform.max_duration_s:
        spec["max_duration_s"] = float(platform.max_duration_s)
    narrated = any(
        v.get("kind") == "voice"
        and v.get("role") in {"narration", "dub"}
        and v.get("shot_id") in starts
        for v in (voice or [])
    )
    if music:
        spec["music"] = {
            "name": input_name(music["asset_id"], music["uri"]),
            # With one level for the whole film it sits lower under a narrator.
            "gain_db": (MUSIC_NARRATED_DB if narrated and not duck else MUSIC_DB) + music_level_db,
        }
        if duck and (speech := _speech(cut, starts, voice or [])):
            spec["music"] |= {"quiet": speech, "quiet_db": MUSIC_SPEECH_DB + music_level_db}
    shown = {i.shot_id: i for i in cut.items}
    lines = [
        {
            "name": input_name(v["asset_id"], v["uri"]),
            "start_s": round(starts[v["shot_id"]] + _into(shown[v["shot_id"]], v), 3),
            # Sound effects sit under the picture's own sound and any dialogue.
            **({"gain_db": _gain(v)} if v.get("kind") == "sfx" else {}),
            **_fit(shown[v["shot_id"]], v),
        }
        for v in (voice or [])
        if v.get("shot_id") in starts and is_heard(shown[v["shot_id"]], v)
    ]
    if lines:
        spec["voice"] = lines
    return spec


def _cue(asset: dict[str, Any]) -> str:
    meta = asset.get("metadata") or {}
    return str(meta.get("cue") or "") if asset.get("kind") == "sfx" else ""


def _into(item: CutItem, asset: dict[str, Any]) -> float:
    """How far into the shot a sound starts. A timed one follows its picture when the shot is
    trimmed."""
    if _cue(asset) != MOMENT:
        return 0.0
    return float(asset["metadata"].get("at_s") or 0) - item.in_s


def is_heard(item: CutItem, asset: dict[str, Any]) -> bool:
    """False for a timed sound whose picture was trimmed away."""
    return 0.0 <= _into(item, asset) < item.duration_s


def _fit(item: CutItem, asset: dict[str, Any]) -> dict[str, Any]:
    """A background ends with its shot; a timed sound starts with its first audible instant."""
    if _cue(asset) == BACKGROUND:
        return {"length_s": item.duration_s}
    return {"skip_silence": True} if _cue(asset) == MOMENT else {}


def _speech(
    cut: Cut, starts: dict[str, float], voice: list[dict[str, Any]]
) -> list[dict[str, float]]:
    """When somebody speaks: the recorded lines, and the shots that are filmed talking."""
    recorded = {
        str(v["shot_id"]): float(v.get("duration_s") or 0)
        for v in voice
        if v.get("kind") == "voice" and v.get("shot_id") in starts
    }
    spans = sorted(
        (starts[i.shot_id], starts[i.shot_id] + (recorded.get(i.shot_id) or i.duration_s))
        for i in cut.items
        if i.dialogue or i.shot_id in recorded
    )
    joined: list[dict[str, float]] = []
    for start, end in spans:
        # The music does not come up for a breath between two lines.
        if joined and start - joined[-1]["end_s"] < MUSIC_BREATH_S:
            joined[-1]["end_s"] = round(max(joined[-1]["end_s"], end), 3)
        else:
            joined.append({"start_s": round(start, 3), "end_s": round(end, 3)})
    return joined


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

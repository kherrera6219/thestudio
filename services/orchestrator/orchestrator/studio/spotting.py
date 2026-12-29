"""Which sounds a clip needs and when each one is heard. Pure.

The Sound Effects role watches a filmed clip, hears what the video model already put in it, and
answers with a background and a few single sounds, each with its second in the clip. The
sound pass (``studio_sound.py``) has every one made by itself, and ``edit.render_spec`` starts
it at that second, also after a person trimmed the shot.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any, Final

from .brief import ProductionBrief
from .project_guidance import guidance
from .qc import image_block

SPOTTING: Final[str] = "sound_spotting"  # shot metadata; only the sound pass writes it
NOTES: Final[str] = "sound_notes"  # shot metadata: the sounds the storyboard names
BACKGROUND, MOMENT = "effects", "moment"  # asset metadata ``cue``

MAX_FRAMES: Final[int] = 16  # for a model that takes no video; the render worker's most
FRAMES_PER_S: Final[float] = 4.0
MAX_MOMENTS: Final[int] = 4
# The render mixes every sound as an input of its own, so a long film gets fewer per shot.
MAX_MOMENTS_IN_FILM: Final[int] = 240
MIN_MOMENT_S: Final[float] = 0.5
MAX_MOMENT_S: Final[float] = 6.0
MAX_WORDS: Final[int] = 300
GAIN_DB: Final[dict[str, float]] = {"soft": -14.0, "normal": -8.0, "loud": -4.0}
UNDER_DIALOGUE_DB: Final[float] = -8.0
# A trim this much past the part that was watched does not need another look.
_SLACK_S: Final[float] = 0.25


@dataclass(frozen=True, slots=True)
class Moment:
    """One sound, and the second of the clip at which it starts."""

    at_s: float
    sound: str
    seconds: float
    level: str = "normal"


@dataclass(frozen=True, slots=True)
class Spotting:
    """What a shot should sound like. ``watched`` is false when only its text was known."""

    background: str
    moments: tuple[Moment, ...] = ()
    watched: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "moments": [asdict(m) for m in self.moments]}


def moments_each(shots: int) -> int:
    """How many timed sounds a shot may have in a film with this many shots."""
    return min(MAX_MOMENTS, MAX_MOMENTS_IN_FILM // max(1, shots))


def frame_times(start_s: float, end_s: float) -> list[float]:
    """The seconds of the clip to look at: evenly spread over the part that is shown."""
    length = max(0.0, end_s - start_s)
    count = max(1, min(MAX_FRAMES, round(length * FRAMES_PER_S)))
    return [round(start_s + length * i / count, 3) for i in range(count)]


def build_prompt(
    brief: ProductionBrief,
    shot: Mapping[str, Any],
    *,
    start_s: float,
    end_s: float,
    frames: Sequence[Mapping[str, Any]],
    audio_b64: str = "",
    video: str = "",
    most: int = MAX_MOMENTS,
) -> str:
    """Ask the Sound Effects role what is heard in one clip, and when."""
    lines = [
        "You are spotting one finished clip of a film for sound effects. Watch the video, or",
        "the frames in order if there is none, and find what makes a sound, and the exact second",
        "at which it is first heard, to a tenth of a second.",
        "Return ONLY JSON with keys:",
        '  "background": "the steady sound of the place for the whole clip, under 25 words",',
        '    or "" when the clip needs none,',
        '  "moments": [{"at_s": second of the clip at which the sound starts,',
        '    "sound": "the one sound, its material and its distance, under 25 words",',
        f'    "seconds": how long it lasts, {MIN_MOMENT_S:g} to {MAX_MOMENT_S:g},',
        '    "level": "soft", "normal" or "loud"}],',
        f"at most {most} moments, those a viewer would miss most. An empty list is a good answer.",
        "Judge from what the clip shows, not from what the description promises: something",
        "that was not filmed gets no sound. When a contact falls between two frames, give the",
        "second between them. Never ask for music, speech or singing.",
        "",
        f"Production: {brief.title}: {brief.logline}",
        f"Type: {brief.content_type}. Tone: {brief.tone or 'unspecified'}.",
        f"Shot {shot.get('id')}: {str(shot.get('description') or '')[:600]}",
    ]
    if shot.get("location"):
        lines.append(f"Location: {shot['location']}")
    if wanted := notes_of(shot):
        lines.append(
            f"The storyboard the client saw asks for these sounds, before your own choice: {wanted}. "
            "List each one first, at the second where it fits the picture, and a steady one as the "
            "background. Leave one out only when the clip's own sound already has it, or when what "
            "makes it should be in the picture and was not filmed."
        )
    if spoken := str(shot.get("dialogue") or shot.get("narration") or "").strip():
        lines.append(f'Spoken over it: "{spoken[:300]}". Leave room for the words.')
    lines.append(f"The film shows the clip from {start_s:g}s to {end_s:g}s.")
    lines.append("")
    lines += guidance("SOUND_EFFECTS", brief.content_type, brief.visual_style)
    lines += [
        image_block(
            f"Frame at {frame.get('at_s', 0)}s",
            str(frame.get("mime_type") or "image/jpeg"),
            str(frame.get("b64") or ""),
        )
        for frame in frames
    ]
    if video:
        lines.append(video)
    if audio_b64:
        lines.append(f"The clip's own sound, from 0s: [data:audio/mpeg;base64,{audio_b64}]")
    if video or audio_b64:
        lines.append(
            "The clip's own sound stays in the film. Use it to find the right second, and leave "
            "out what it already does well, the background too."
        )
    else:
        lines.append("You can't hear the clip's own sound, which stays in the film.")
    return "\n".join(lines)


def notes_of(shot: Mapping[str, Any]) -> str:
    """The sounds the storyboard names for this shot: planned, or typed by the client."""
    return str((shot.get("metadata") or {}).get(NOTES) or "").strip()[:MAX_WORDS]


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except TypeError, ValueError:
        return None
    return number if number == number else None


def _moment(raw: Any, start_s: float, end_s: float) -> Moment | None:
    """One sound of the answer; None when it is no sound or falls outside the shown part."""
    if not isinstance(raw, Mapping):
        return None
    at, words = _number(raw.get("at_s")), " ".join(str(raw.get("sound") or "").split())
    if at is None or not words or not start_s <= at < end_s:
        return None
    seconds = _number(raw.get("seconds")) or 1.0
    level = str(raw.get("level") or "").strip().lower()
    return Moment(
        round(at, 2),
        words[:MAX_WORDS],
        round(max(MIN_MOMENT_S, min(MAX_MOMENT_S, seconds)), 2),
        level if level in GAIN_DB else "normal",
    )


def parse(raw: Any, *, start_s: float, end_s: float, most: int = MAX_MOMENTS) -> Spotting | None:
    """Read the answer; None when it is not one, so that the shot gets its plain effect."""
    if not isinstance(raw, Mapping) or not isinstance(raw.get("moments"), list):
        return None
    background = raw.get("background")
    found = (_moment(item, start_s, end_s) for item in raw["moments"])
    # The first ones named are the ones that matter most.
    kept = [m for m in found if m is not None][:most]
    return Spotting(
        " ".join(background.split())[:MAX_WORDS] if isinstance(background, str) else "",
        tuple(sorted(kept, key=lambda m: m.at_s)),
        watched=True,
    )


def from_dict(saved: Mapping[str, Any]) -> Spotting:
    """A spotting as it was saved on its shot."""
    return Spotting(
        str(saved.get("background") or ""),
        tuple(Moment(**m) for m in saved.get("moments") or []),
        bool(saved.get("watched")),
    )


def still_fits(saved: Any, clips: Sequence[str], start_s: float, end_s: float) -> bool:
    """Whether a saved spotting is of this clip and covers the part that is shown now.

    ``clips`` are the clip and those it was made from by a repair, which keeps the movement.
    """
    if not isinstance(saved, Mapping) or not saved.get("id"):
        return False
    if str(saved.get("asset_id") or "") not in clips:
        return False
    watched_from, watched_to = float(saved.get("from_s") or 0), float(saved.get("to_s") or 0)
    return watched_from - _SLACK_S <= start_s and end_s <= watched_to + _SLACK_S


def versions(asset: Mapping[str, Any], by_id: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """The clip and the clips it was repaired from: what happens when is the same in all."""
    found: list[str] = []
    current: Mapping[str, Any] | None = asset
    while current is not None and str(current["asset_id"]) not in found:
        found.append(str(current["asset_id"]))
        current = by_id.get(str((current.get("metadata") or {}).get("repair_of") or ""))
    return found

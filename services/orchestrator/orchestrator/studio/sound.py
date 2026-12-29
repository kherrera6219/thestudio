"""The sound pass: sound effects for every shot and a score (gap fix after PR 13).

Dialogue comes with the footage (the video model's own audio). The sound pass
adds the rest: for each shot a background and the sounds that were spotted in its
clip (``spotting.py``), each at its own second, and one instrumental score for the
production, which the render repeats if it is shorter than the cut. A shot nobody could
watch gets one cue made from its description. Pure: generation lives in
``studio_sound.py``, mixing in ``edit.render_spec`` and the render worker.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from . import spotting
from .brief import ProductionBrief
from .edit import CutItem, is_heard
from .shoot import left_out

SFX_ROLE: Final[str] = "sfx"
SCORE_ROLE: Final[str] = "music"
EFFECT_MAX_S: Final[float] = 30.0
EFFECT_MIN_S: Final[float] = 0.5
SFX_GAIN_DB: Final[float] = -8.0
# Effects under a line of dialogue sit lower still, so the words stay clear.
SFX_UNDER_DIALOGUE_GAIN_DB: Final[float] = -16.0
SCORE_MAX_S: Final[float] = 180.0
SCORE_MIN_S: Final[float] = 15.0
MUSIC_NOTES: Final[str] = "music_notes"  # shot metadata: what the storyboard wants of the music
MAX_MUSIC_NOTES: Final[int] = 600
_NOTHING_ELSE: Final[str] = "No music, no speech, no singing."


@dataclass(frozen=True, slots=True)
class EffectJob:
    shot_id: str
    prompt: str
    duration_s: float
    gain_db: float = SFX_GAIN_DB
    # What the asset says about itself, so that the edit knows where it goes.
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> tuple[str, float]:
        return cue_key(self.metadata)


def cue_key(metadata: Mapping[str, Any]) -> tuple[str, float]:
    """Which cue of its shot an effect is."""
    return str(metadata.get("cue") or spotting.BACKGROUND), float(metadata.get("at_s") or 0)


def effect_prompt(shot: Mapping[str, Any], brief: ProductionBrief) -> str:
    """What the effects model is asked for one shot: what is heard, never music or speech."""
    parts = [
        f"Sound effects and ambience for this moment: {str(shot.get('description') or '').strip()}"
    ]
    location = str(shot.get("location") or "").strip()
    if location:
        parts.append(f"Setting: {location}.")
    if brief.tone:
        parts.append(f"Mood: {brief.tone}.")
    if wanted := spotting.notes_of(shot):
        parts.append(f"To be heard: {wanted}.")
    parts.append(f"Realistic, layered foley and room tone. {_NOTHING_ELSE}")
    return " ".join(parts)


def shots_with_sound(plan: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The shots that get effects: long enough, not rejected and not left out."""
    return [
        shot
        for scene in plan
        for shot in scene.get("shots") or []
        if shot.get("status") != "rejected"
        and not left_out(shot)
        and float(shot.get("duration_s") or 0) >= EFFECT_MIN_S
    ]


def effect_jobs(
    shot: Mapping[str, Any],
    brief: ProductionBrief,
    spotted: spotting.Spotting,
    *,
    seconds: float,
    marks: Mapping[str, Any],
    have: Iterable[tuple[str, float]] = (),
) -> list[EffectJob]:
    """The cues of one shot that are not made yet. ``marks`` go on every one of them."""
    sid, gain = str(shot.get("id")), effect_gain(shot)
    jobs = []
    if not spotted.watched or spotted.background:
        jobs.append(
            EffectJob(
                sid,
                f"The steady background sound of a place: {spotted.background}. Even from start "
                f"to end, nothing sudden. {_NOTHING_ELSE}"
                if spotted.watched
                else effect_prompt(shot, brief),
                round(max(EFFECT_MIN_S, min(EFFECT_MAX_S, seconds)), 2),
                gain,
                {**marks, "cue": spotting.BACKGROUND},
            )
        )
    lower = spotting.UNDER_DIALOGUE_DB if gain == SFX_UNDER_DIALOGUE_GAIN_DB else 0.0
    jobs += [
        EffectJob(
            sid,
            f"{m.sound}. One clean sound that starts at once. {_NOTHING_ELSE}",
            m.seconds,
            spotting.GAIN_DB[m.level] + lower,
            {**marks, "cue": spotting.MOMENT, "at_s": m.at_s, "sound": m.sound},
        )
        for m in spotted.moments
    ]
    done = set(have)
    return [job for job in jobs if job.key not in done]


def effects_of(
    item: CutItem, made: list[dict[str, Any]], by_id: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """The effects of one shot: those of its newest spotting, each cue once.

    A timed sound belongs to the clip it was found in, so it goes when another take plays.
    """

    def meta(asset: dict[str, Any]) -> dict[str, Any]:
        return asset.get("metadata") or {}

    made = sorted(made, key=lambda a: str(a.get("created_at") or ""))
    if not made:
        return []
    newest = str(meta(made[-1]).get("spotting") or "")
    clips = spotting.versions(by_id.get(item.asset_id) or {"asset_id": item.asset_id}, by_id)
    cues = {
        cue_key(meta(asset)): asset
        for asset in made
        if str(meta(asset).get("spotting") or "") == newest
        and (meta(asset).get("cue") != spotting.MOMENT or meta(asset).get("clip_asset_id") in clips)
        and is_heard(item, asset)
    }
    return list(cues.values())


def music_notes(plan: Sequence[Mapping[str, Any]]) -> str:
    """What the storyboard asks of the music, in the order of the film."""
    notes = [
        str((shot.get("metadata") or {}).get(MUSIC_NOTES) or "").strip()
        for scene in plan
        for shot in scene.get("shots") or []
        if not left_out(shot)
    ]
    return "; ".join(dict.fromkeys(n for n in notes if n))[:MAX_MUSIC_NOTES]


def score_prompt(brief: ProductionBrief, wanted: str = "", notes: str = "") -> str:
    """The score's prompt: an original instrumental bed in the production's mood.

    ``wanted`` is what the user asked for after hearing the last one, ``notes`` what the
    storyboard asks for, shot by shot.
    """
    mood = brief.tone or "warm"
    return (
        f'Original instrumental film score for "{brief.title}": {brief.logline} '
        f"Mood: {mood}. Style to fit {brief.visual_style} visuals and a "
        f"{brief.content_type} piece. Sits under dialogue, builds gently, ends cleanly. "
        + (f"In the order of the film: {notes}. " if notes else "")
        + (f"The client asked for: {wanted}. " if wanted else "")
        + "No vocals, no lyrics, no existing melodies."
    )


def score_seconds(runtime_s: float) -> float:
    """How long a score to ask for; the render repeats it under longer cuts."""
    return round(max(SCORE_MIN_S, min(SCORE_MAX_S, float(runtime_s or 0))), 1)


def effect_gain(shot: Mapping[str, Any]) -> float:
    return SFX_UNDER_DIALOGUE_GAIN_DB if str(shot.get("dialogue") or "").strip() else SFX_GAIN_DB

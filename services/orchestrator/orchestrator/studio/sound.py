"""The sound pass: a sound effect under every shot and a score (gap fix after PR 13).

Dialogue comes with the footage (the video model's own audio). The sound pass
adds the rest: one effects-and-ambience cue per shot, laid under the shot at a
lower level, and one instrumental score for the production, which the render
repeats if it is shorter than the cut. Pure: generation lives in
``studio_sound.py``, mixing in ``edit.render_spec`` and the render worker.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from .brief import ProductionBrief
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


@dataclass(frozen=True, slots=True)
class EffectJob:
    shot_id: str
    prompt: str
    duration_s: float
    gain_db: float = SFX_GAIN_DB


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
    parts.append("Realistic, layered foley and room tone. No music, no speech, no singing.")
    return " ".join(parts)


def effect_jobs(
    plan: Sequence[Mapping[str, Any]],
    brief: ProductionBrief,
    have: Iterable[str] = (),
) -> list[EffectJob]:
    """One effects cue for each shot that has none yet and was not rejected."""
    done = set(have)
    jobs = []
    for scene in plan:
        for shot in scene.get("shots") or []:
            sid = str(shot.get("id"))
            if sid in done or shot.get("status") == "rejected" or left_out(shot):
                continue
            seconds = float(shot.get("duration_s") or 0)
            if seconds < EFFECT_MIN_S:
                continue
            jobs.append(
                EffectJob(
                    sid,
                    effect_prompt(shot, brief),
                    round(min(EFFECT_MAX_S, seconds), 2),
                    effect_gain(shot),
                )
            )
    return jobs


def score_prompt(brief: ProductionBrief, wanted: str = "") -> str:
    """The score's prompt: an original instrumental bed in the production's mood.

    ``wanted`` is what the user asked for after hearing the last one.
    """
    mood = brief.tone or "warm"
    return (
        f'Original instrumental film score for "{brief.title}": {brief.logline} '
        f"Mood: {mood}. Style to fit {brief.visual_style} visuals and a "
        f"{brief.content_type} piece. Sits under dialogue, builds gently, ends cleanly. "
        + (f"The client asked for: {wanted}. " if wanted else "")
        + "No vocals, no lyrics, no existing melodies."
    )


def score_seconds(runtime_s: float) -> float:
    """How long a score to ask for; the render repeats it under longer cuts."""
    return round(max(SCORE_MIN_S, min(SCORE_MAX_S, float(runtime_s or 0))), 1)


def effect_gain(shot: Mapping[str, Any]) -> float:
    return SFX_UNDER_DIALOGUE_GAIN_DB if str(shot.get("dialogue") or "").strip() else SFX_GAIN_DB

"""Narration: the voice-over pass for explainers, faceless videos and any shot
the script gives a narrator line (gap fix after the 2026-12-20 code review).

The video model speaks dialogue inside its own clip. Narration is different:
one narrator, generated with text-to-speech per shot and laid over the shot at
its start, so the cut keeps one voice from the first shot to the last. Pure:
generation lives in ``studio_narration.py``, mixing in ``edit.render_spec``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from . import comic
from .brief import ProductionBrief
from .shoot import left_out

NARRATION_ROLE: Final[str] = "narration"
WORDS_PER_SECOND: Final[float] = 2.5  # the script's speaking pace
MIN_LINE_S: Final[float] = 0.5
# Gemini TTS prebuilt voices (2026-12). The brief may name one as narrator_voice.
GEMINI_VOICES: Final[frozenset[str]] = frozenset(
    {
        "Zephyr",
        "Puck",
        "Charon",
        "Kore",
        "Fenrir",
        "Leda",
        "Orus",
        "Aoede",
        "Callirrhoe",
        "Autonoe",
        "Enceladus",
        "Iapetus",
        "Umbriel",
        "Algieba",
        "Despina",
        "Erinome",
        "Algenib",
        "Rasalgethi",
        "Laomedeia",
        "Achernar",
        "Alnilam",
        "Schedar",
        "Gacrux",
        "Pulcherrima",
        "Achird",
        "Zubenelgenubi",
        "Vindemiatrix",
        "Sadachbia",
        "Sadaltager",
        "Sulafat",
    }
)
DEFAULT_VOICE: Final[str] = "Charon"  # informative, even
# A narrator over the score: the score drops further while someone is talking.
MUSIC_GAIN_UNDER_NARRATION_DB: Final[float] = -22.0


@dataclass(frozen=True, slots=True)
class NarrationJob:
    shot_id: str
    text: str
    delivery: str  # how to say it; the model speaks ``text`` word for word
    duration_s: float
    voice: str


def narrator_voice(raw_brief: Mapping[str, Any] | None) -> str:
    """The narrator's voice: the brief's ``narrator_voice`` if it is a known voice."""
    wanted = str((raw_brief or {}).get("narrator_voice") or "").strip()
    for voice in GEMINI_VOICES:
        if voice.lower() == wanted.lower():
            return voice
    return DEFAULT_VOICE


def delivery(brief: ProductionBrief) -> str:
    """How the narrator should sound, from the brief's tone and audience."""
    tone = brief.tone or "warm and clear"
    who = f" for {brief.audience}" if brief.audience else ""
    return f"Read as a narrator{who}, {tone}, natural pace, no music"


def spoken_seconds(text: str) -> float:
    return round(max(MIN_LINE_S, len(str(text or "").split()) / WORDS_PER_SECOND), 2)


def narration_jobs(
    plan: Sequence[Mapping[str, Any]],
    brief: ProductionBrief,
    have: Iterable[str] = (),
    *,
    voice: str = DEFAULT_VOICE,
) -> list[NarrationJob]:
    """One narration line for each shot that has a line, no audio yet and was not rejected."""
    done = set(have)
    jobs = []
    for scene in plan:
        for shot in scene.get("shots") or []:
            sid = str(shot.get("id"))
            text = str(shot.get("narration") or "").strip()
            if not text or sid in done or shot.get("status") == "rejected" or left_out(shot):
                continue
            how = delivery(brief)
            # Beside a line of dialogue the note is about the character, not the narrator.
            if not shot.get("dialogue") and (note := comic.note(shot, "voice_notes")):
                how = f"{how}. In this line: {note}"
            jobs.append(NarrationJob(sid, text, how, spoken_seconds(text), voice))
    return jobs


def runs_long(asset_seconds: float | None, shot_seconds: float, *, slack_s: float = 0.5) -> bool:
    """A generated line longer than its shot spills into the next one."""
    return bool(asset_seconds) and float(asset_seconds or 0) > float(shot_seconds) + slack_s

"""Scenes and shots: the plan of a production.

Video models produce short clips, so every production is built shot by shot.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Final

# How the picture changes into a shot (``timeline.TRANSITIONS``); the first is the usual one.
JOINS: Final[tuple[str, ...]] = ("cut", "fade", "black")


@dataclass(frozen=True, slots=True)
class Flow:
    """How a shot picks up from the one before it and hands over to the next."""

    opens: str = ""
    ends: str = ""
    join: str = "cut"

    def to_dict(self) -> dict[str, str]:
        return {"opens": self.opens, "ends": self.ends, "join": self.join}


@dataclass(slots=True)
class Shot:
    id: str
    scene_id: str
    description: str
    duration_s: float
    style: str = "stylized"
    characters: list[str] = field(default_factory=list)
    location: str = ""
    dialogue: str = ""
    camera: str = ""
    vfx: bool = False
    # A voice-over line over the shot (explainers, faceless videos), spoken by a
    # narrator the studio generates with text-to-speech, not by the video model.
    narration: str = ""
    # Planned by the Flow Master once the script is approved (``flow.py``).
    flow: Flow = field(default_factory=Flow)


@dataclass(slots=True)
class Scene:
    id: str
    title: str
    shots: list[Shot] = field(default_factory=list)
    # Episodes and features group scenes into chapters (build-out PR 12).
    chapter: str = ""
    # Features group chapters (sequences) into acts (build-out PR 13).
    act: str = ""


def slug(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")
    return cleaned or "item"


def total_runtime_s(scenes: list[Scene]) -> float:
    return sum(shot.duration_s for scene in scenes for shot in scene.shots)


def runtime_issues(
    scenes: list[Scene], target_runtime_s: float, tolerance: float = 0.1
) -> list[str]:
    """Flag a shot list whose total runtime misses the brief's target."""
    total = total_runtime_s(scenes)
    if target_runtime_s <= 0:
        return []
    if abs(total - target_runtime_s) > target_runtime_s * tolerance:
        return [f"Shot list runs {total:.0f}s; the brief asks for about {target_runtime_s:.0f}s."]
    return []

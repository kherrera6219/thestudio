"""Scenes and shots planned as dependency-ordered slices.

Video models produce short clips, so every production is built shot by shot.
This module turns a shot list into theFactory's slice format and reuses its
wave scheduler (``studio/scheduling.py``):

1. Look development: one slice per character and per location (reference art
   that keeps every shot consistent).
2. Shots: one slice per shot, each waiting only on the references it uses, so
   independent shots generate in parallel and a failed shot is retried alone.
3. Edit: the assembly waits on every shot.
4. Masters: one per aspect ratio, after the edit.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .scheduling import group_slices_into_waves, topological_sort_slices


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


def plan_production_slices(
    scenes: list[Scene],
    *,
    aspect_ratios: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Return slice dicts (``id``, ``kind``, ``files``, ``depends_on``) for the plan."""
    slices: list[dict[str, Any]] = []
    char_ids: dict[str, str] = {}
    loc_ids: dict[str, str] = {}

    for scene in scenes:
        for shot in scene.shots:
            for name in shot.characters:
                key = slug(name)
                if key not in char_ids:
                    char_ids[key] = f"lookdev-character-{key}"
                    slices.append(
                        {
                            "id": char_ids[key],
                            "kind": "lookdev_character",
                            "title": f"Character reference: {name}",
                            "files": [f"refs/characters/{key}.png"],
                            "depends_on": [],
                        }
                    )
            if shot.location:
                key = slug(shot.location)
                if key not in loc_ids:
                    loc_ids[key] = f"lookdev-location-{key}"
                    slices.append(
                        {
                            "id": loc_ids[key],
                            "kind": "lookdev_location",
                            "title": f"Location reference: {shot.location}",
                            "files": [f"refs/locations/{key}.png"],
                            "depends_on": [],
                        }
                    )

    shot_ids: list[str] = []
    for scene in scenes:
        for shot in scene.shots:
            sid = f"shot-{slug(shot.id)}"
            shot_ids.append(sid)
            deps = [char_ids[slug(n)] for n in shot.characters]
            if shot.location:
                deps.append(loc_ids[slug(shot.location)])
            slices.append(
                {
                    "id": sid,
                    "kind": "shot",
                    "title": f"{scene.title}: {shot.description}",
                    "scene_id": scene.id,
                    "style": shot.style,
                    "vfx": shot.vfx,
                    "duration_s": shot.duration_s,
                    "files": [f"shots/{slug(shot.id)}.mp4"],
                    "depends_on": deps,
                }
            )

    if shot_ids:
        slices.append(
            {
                "id": "edit-assembly",
                "kind": "edit",
                "title": "Assemble the cut with sound and color",
                "files": ["edit/cut.mp4"],
                "depends_on": shot_ids,
            }
        )
        for ratio in aspect_ratios or ["16:9"]:
            tag = ratio.replace(":", "x")
            slices.append(
                {
                    "id": f"master-{tag}",
                    "kind": "master",
                    "title": f"Platform master {ratio}",
                    "files": [f"masters/master-{tag}.mp4"],
                    "depends_on": ["edit-assembly"],
                }
            )
    return slices


def plan_production_waves(
    scenes: list[Scene],
    *,
    aspect_ratios: list[str] | None = None,
) -> list[list[dict[str, Any]]]:
    """Plan slices and group them into parallel waves with the wave scheduler."""
    ordered = topological_sort_slices(plan_production_slices(scenes, aspect_ratios=aspect_ratios))
    return group_slices_into_waves(ordered)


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

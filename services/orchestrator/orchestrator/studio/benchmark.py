"""Test briefs and how a run is scored (build-out PR 8). Pure.

The same fixed briefs are written and scored on every change, so a swap of
model, prompt or rule shows up as a change in the numbers instead of a feeling.
Scoring here covers what can be checked without generating media: does the
script fit the runtime, are shots a usable length, is there a hook in the
first seconds, does dialogue fit its time, are only the brief's characters on
screen, did the Script Editor approve it, and did Legal raise anything.
"""

from __future__ import annotations

from typing import Any, Final

from .brief import ProductionBrief, normalize_brief
from .script import MAX_SHOT_S, MIN_SHOT_S, RUNTIME_TOLERANCE, WORDS_PER_SECOND
from .shots import Scene, total_runtime_s

HOOK_WINDOW_S: Final[float] = 3.0

TEST_BRIEFS: Final[tuple[dict[str, Any], ...]] = (
    {
        "key": "paper-boat",
        "title": "Paper Boat",
        "logline": "A paper boat sails through a flooded city to find the child who folded it.",
        "content_type": "narrative",
        "visual_style": "animation",
        "target_runtime_s": 90,
        "platforms": ["tiktok", "youtube_shorts"],
        "characters": [{"name": "Pip", "description": "a folded paper boat with a pencil star"}],
        "locations": ["flooded street", "attic window"],
    },
    {
        "key": "why-bread-rises",
        "title": "Why Bread Rises",
        "logline": "A fast explainer of how yeast turns sugar into the bubbles that lift bread.",
        "content_type": "explainer",
        "visual_style": "stylized",
        "target_runtime_s": 75,
        "platforms": ["youtube_shorts"],
        "characters": [],
        "locations": ["kitchen counter", "inside the dough"],
    },
    {
        "key": "lantern-ad",
        "title": "Lantern Camp Light",
        "logline": "A 65-second ad for a made-up solar camping lantern that lasts all night.",
        "content_type": "ad",
        "visual_style": "photoreal",
        "target_runtime_s": 65,
        "platforms": ["tiktok", "youtube"],
        "characters": [
            {
                "name": "Hiker",
                "description": "an adult hiker in a green jacket, face mostly hidden by a hood",
            }
        ],
        "locations": ["mountain campsite at dusk"],
    },
    {
        "key": "neon-tide",
        "title": "Neon Tide",
        "logline": "A music video for an original synthwave track: a city that glows with the tide.",
        "content_type": "music_video",
        "visual_style": "stylized",
        "target_runtime_s": 120,
        "platforms": ["youtube"],
        "characters": [],
        "locations": ["neon harbour", "rooftop at night"],
    },
    {
        "key": "quiet-forest",
        "title": "The Quiet Forest",
        "logline": "A faceless-channel story about a forest that goes silent before a storm.",
        "content_type": "faceless_channel",
        "visual_style": "photoreal",
        "target_runtime_s": 100,
        "platforms": ["youtube_shorts", "facebook_reels"],
        "characters": [],
        "locations": ["pine forest", "storm clouds over a ridge"],
    },
)


def load_test_brief(key: str) -> ProductionBrief:
    """One of the fixed briefs, normalized."""
    raw = next(b for b in TEST_BRIEFS if b["key"] == key)
    return normalize_brief({k: v for k, v in raw.items() if k != "key"})[0]


def score_script(
    brief: ProductionBrief,
    scenes: list[Scene],
    *,
    editor_approved: bool,
    rights_flags: int,
    drafts: int,
) -> dict[str, Any]:
    """Score one script from 0 to 100 with the reasons for every lost point."""
    shots = [shot for scene in scenes for shot in scene.shots]
    target = float(brief.target_runtime_s or 0)
    total = total_runtime_s(scenes)
    checks: dict[str, float] = {}
    notes: list[str] = []
    if target:
        miss = abs(total - target) / target
        checks["runtime_fit"] = 1.0 if miss <= RUNTIME_TOLERANCE else max(0.0, 1 - miss)
        if miss > RUNTIME_TOLERANCE:
            notes.append(f"runtime {total:.0f}s for a {target:.0f}s target")
    else:
        checks["runtime_fit"] = 0.0
    if shots:
        good = [s for s in shots if MIN_SHOT_S <= s.duration_s <= MAX_SHOT_S]
        checks["shot_lengths"] = len(good) / len(shots)
        if len(good) < len(shots):
            notes.append(f"{len(shots) - len(good)} shots outside {MIN_SHOT_S:g}-{MAX_SHOT_S:g}s")
        first = shots[0]
        checks["hook"] = (
            1.0 if first.duration_s <= HOOK_WINDOW_S and first.description.strip() else 0.0
        )
        if not checks["hook"]:
            notes.append(f"no hook in the first {HOOK_WINDOW_S:g}s")
        spoken = [s for s in shots if s.dialogue.strip()]
        fits = [
            s for s in spoken if len(s.dialogue.split()) <= s.duration_s * WORDS_PER_SECOND * 1.2
        ]
        checks["dialogue_pace"] = len(fits) / len(spoken) if spoken else 1.0
        if len(fits) < len(spoken):
            notes.append(f"{len(spoken) - len(fits)} lines too long for their shot")
        known = {c.name.strip().lower() for c in brief.characters}
        if known:
            cast_ok = [s for s in shots if all(n.strip().lower() in known for n in s.characters)]
            checks["cast"] = len(cast_ok) / len(shots)
            if len(cast_ok) < len(shots):
                notes.append("characters outside the brief")
        else:
            checks["cast"] = 1.0
    else:
        checks.update({"shot_lengths": 0.0, "hook": 0.0, "dialogue_pace": 0.0, "cast": 0.0})
        notes.append("no shots")
    checks["editor_approved"] = 1.0 if editor_approved else 0.0
    if not editor_approved:
        notes.append("the Script Editor did not approve it")
    checks["rights_clear"] = 1.0 if rights_flags == 0 else 0.0
    if rights_flags:
        notes.append(f"{rights_flags} rights flags")
    checks["first_draft"] = 1.0 if drafts <= 1 else 0.5 if drafts == 2 else 0.0
    weights = {
        "runtime_fit": 20,
        "shot_lengths": 15,
        "hook": 15,
        "dialogue_pace": 10,
        "cast": 10,
        "editor_approved": 15,
        "rights_clear": 10,
        "first_draft": 5,
    }
    score = round(sum(weights[k] * checks[k] for k in weights), 1)
    return {
        "score": score,
        "checks": {k: round(v, 3) for k, v in checks.items()},
        "notes": notes,
        "runtime_s": round(total, 1),
        "shots": len(shots),
    }


def aggregate(results: list[dict[str, Any]]) -> dict[str, Any]:
    """The run's average and its weakest brief."""
    scored = [r for r in results if isinstance(r.get("score"), int | float)]
    if not scored:
        return {"average": None, "lowest": None, "briefs": 0}
    lowest = min(scored, key=lambda r: r["score"])
    return {
        "average": round(sum(r["score"] for r in scored) / len(scored), 1),
        "lowest": {"key": lowest.get("key"), "score": lowest["score"]},
        "briefs": len(scored),
    }


def compare(current: dict[str, Any], previous: dict[str, Any] | None) -> dict[str, Any]:
    """Change against the previous run, per brief and on average."""
    if not previous:
        return {"previous_run_id": None, "average_delta": None, "briefs": {}}
    before = {r.get("key"): r.get("score") for r in previous.get("results") or []}
    deltas = {
        r["key"]: round(r["score"] - before[r["key"]], 1)
        for r in current.get("results") or []
        if isinstance(before.get(r.get("key")), int | float)
        and isinstance(r.get("score"), int | float)
    }
    avg_now = (current.get("aggregate") or {}).get("average")
    avg_then = (previous.get("aggregate") or {}).get("average")
    return {
        "previous_run_id": previous.get("run_id"),
        "average_delta": round(avg_now - avg_then, 1)
        if avg_now is not None and avg_then is not None
        else None,
        "briefs": deltas,
    }

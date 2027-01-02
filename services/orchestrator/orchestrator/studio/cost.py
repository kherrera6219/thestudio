"""Per-production cost estimate and the approval gate.

The Line Producer prices a plan before anything is generated. The person
approves that estimate together with the brief. Rates come from configuration because
provider prices change; nothing here hard-codes a provider's price.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from .shots import Scene


@dataclass(frozen=True, slots=True)
class Rates:
    """USD prices used for an estimate. All values come from configuration."""

    video_per_second: float = 0.0
    xai_video_per_second: float = 0.0  # Grok Imagine, the second video model (PR 11)
    xai_video_720p_per_second: float = 0.0  # its clips with reference images stop at 720p
    seedance_per_million_tokens: float = 0.0  # Seedance, the third; BytePlus bills tokens
    image_per_item: float = 0.0
    voice_per_second: float = 0.0
    music_per_second: float = 0.0
    music_per_item: float = 0.0  # Lyria bills each piece, however long
    llm_flat: float = 0.0  # planning, writing and the final reviews
    llm_per_shot: float = 0.0  # Legal reads every prompt; most prompts belong to a shot
    sfx_per_item: float = 0.0  # one shot: watching its clip, and making what is heard in it
    sfx_per_second: float = 0.0  # the effects provider's reservation rate
    qc_per_second: float = 0.0  # a multimodal model watching the footage
    retake_factor: float = 1.5  # expected takes per shot, including rejected ones

    @classmethod
    def from_mapping(cls, data: dict[str, Any] | None) -> Rates:
        data = data or {}
        values = {}
        for key in cls.__dataclass_fields__:
            if key in data:
                values[key] = float(data[key])
        return cls(**values)


@dataclass(frozen=True, slots=True)
class CostEstimate:
    total_usd: float
    lines: dict[str, float] = field(default_factory=dict)
    shots: int = 0
    runtime_s: float = 0.0


# Planning assumptions for an estimate made before a shot list exists.
# A second costs the same in a long clip, but every clip brings its own picture, checks and sound,
# and short clips do not cut together well. So every clip is filmed at this length or longer.
SHOT_SECONDS = 10.0
DIALOGUE_SHARE = 0.5  # share of runtime with voice
# What watching a draft together costs: the Mix Reviewer's notes, then the compared ones.
DRAFT_REVIEW_USD = 0.5
# What the Flow Master's look at one cut costs: ten pictures, five from each side.
CUT_CHECK_USD = 0.06
# The Mix Reviewer and the Director screening the finished cut.
FINAL_REVIEW_USD = 0.5
REFERENCE_IMAGES_PER_CHARACTER = 3  # front, side and expression sheet
REFERENCE_IMAGES_PER_LOCATION = 2
SFX_PER_SHOT = 1
# Video models make and bill whole seconds: Gemini Omni 3 to 15 s, Grok Imagine 1 to 15 s,
# Seedance 4 to 15 s.
MIN_CLIP_SECONDS = 3
MAX_CLIP_SECONDS = 15
# The longest clip Omni takes to change (Gemini API documentation, checked 2026-12-28). Google's
# announcement of Omni 1.2 says 15, but nobody has tried that with an uploaded clip.
MAX_REPAIR_S = 10.0


def billed_clip_seconds(duration_s: float) -> float:
    """The seconds the default video model bills for one shot's clip."""
    wanted = math.ceil(max(0.0, float(duration_s or 0)))
    return float(min(MAX_CLIP_SECONDS, max(MIN_CLIP_SECONDS, wanted)))


def expected_shots(runtime_s: float) -> int:
    """How many shots a film this long has when nobody has planned them yet.

    Rounded down, so that each one still gets its 10 seconds: 25 seconds are two clips.
    """
    return max(1, math.floor(runtime_s / SHOT_SECONDS)) if runtime_s > 0 else 0


def fewest_shots(runtime_s: float) -> int:
    """The same film in the longest clips there are."""
    return math.ceil(runtime_s / MAX_CLIP_SECONDS) if runtime_s > 0 else 0


def clip_runtime(runtime_s: float) -> float:
    """The nearest length that clips of 10 to 15 seconds add up to.

    One clip makes 10 to 15 seconds and two make 20 to 30, so nothing makes 16 to 19.
    """
    one, two = float(MAX_CLIP_SECONDS), 2 * SHOT_SECONDS
    if one < runtime_s < two:
        return one if runtime_s - one < two - runtime_s else two
    return max(SHOT_SECONDS, runtime_s) if runtime_s > 0 else 0.0


# The comic strips of the storyboard. About so many panels show a second of action; a page
# holds few enough of them that the image model draws each one, in order.
PANELS_PER_SECOND = 2 / 3
MIN_PANELS = 3
MAX_PANELS = 12
PANELS_PER_PAGE = 4


def usual_panels(duration_s: float) -> int:
    """How many comic panels a shot of this length usually needs; the action decides."""
    return min(MAX_PANELS, max(MIN_PANELS, round(float(duration_s or 0) * PANELS_PER_SECOND)))


def comic_pages(panels: int) -> int:
    """How many pictures it takes to draw a shot with so many panels."""
    return math.ceil(panels / PANELS_PER_PAGE)


def _music_cost(runtime_s: float, rates: Rates) -> float:
    """One score for the production; nothing without a runtime to score."""
    if runtime_s <= 0:
        return 0.0
    return rates.music_per_item + runtime_s * rates.music_per_second


def cuts_cost(cuts: int, rates: Rates) -> float:
    """Looking at so many cuts; nothing when no model is paid."""
    return max(0, cuts) * CUT_CHECK_USD if rates.llm_flat else 0.0


def _review_cost(runtime_s: float, shots: int, rates: Rates) -> float:
    """Watching every clip, every cut, and the draft as a whole when models are paid."""
    together = DRAFT_REVIEW_USD if runtime_s > 0 and rates.llm_flat else 0.0
    watching = runtime_s * rates.qc_per_second + cuts_cost(shots - 1, rates)
    return watching * rates.retake_factor + together


def estimate_from_runtime(
    target_runtime_s: float,
    rates: Rates,
    *,
    characters: int = 1,
    locations: int = 1,
) -> CostEstimate:
    """Estimate a production before the script exists, from its runtime alone.

    The Producer locks the brief with this estimate. Once the script produces a
    shot list, ``estimate_production_cost`` re-prices it, and the production
    stops for approval if that exceeds the cap.
    """
    runtime = max(0.0, float(target_runtime_s))
    shots = expected_shots(runtime)
    references = (
        max(0, characters) * REFERENCE_IMAGES_PER_CHARACTER
        + max(0, locations) * REFERENCE_IMAGES_PER_LOCATION
    )
    # Shots seldom end on a whole second, so about half a second per clip is cut away.
    # A short shot is billed as the shortest clip the model makes.
    video_s = max(float(shots * MIN_CLIP_SECONDS), runtime + shots * 0.5)
    lines = {
        "video": video_s * rates.video_per_second * rates.retake_factor,
        "reference_images": references * rates.image_per_item,
        "storyboard": shots
        * comic_pages(usual_panels(runtime / max(1, shots)))
        * rates.image_per_item,
        "voice": runtime * DIALOGUE_SHARE * rates.voice_per_second,
        "music": _music_cost(runtime, rates),
        "sound_effects": shots * SFX_PER_SHOT * rates.sfx_per_item,
        "quality_review": _review_cost(runtime, shots, rates),
        "writing_and_review": rates.llm_flat + shots * rates.llm_per_shot,
    }
    lines = {k: round(v, 2) for k, v in lines.items()}
    return CostEstimate(
        total_usd=round(sum(lines.values()), 2), lines=lines, shots=shots, runtime_s=runtime
    )


def finishing_cost(shots: list[dict[str, Any]], rates: Rates, *, sounds: int = 0) -> float:
    """What is still to pay once every clip is good: narration, music, the last reviews, and
    the effects of ``sounds`` shots."""
    if not shots or rates == Rates():
        return 0.0
    runtime = sum(float(s.get("duration_s") or 0) for s in shots)
    spoken = sum(float(s.get("duration_s") or 0) for s in shots if s.get("narration"))
    return round(
        spoken * rates.voice_per_second
        + _music_cost(runtime, rates)
        + sounds * rates.sfx_per_item
        + FINAL_REVIEW_USD,
        2,
    )


def estimate_production_cost(
    scenes: list[Scene],
    rates: Rates,
    *,
    reference_images: int = 0,
    music_runtime_s: float | None = None,
) -> CostEstimate:
    """Estimate a production's generation cost from its shot list."""
    shot_list = [shot for scene in scenes for shot in scene.shots]
    runtime = sum(s.duration_s for s in shot_list)
    # Dialogue comes with the video model's own audio; only narration is synthesized.
    narration_s = sum(s.duration_s for s in shot_list if s.narration.strip())
    video_s = sum(billed_clip_seconds(s.duration_s) for s in shot_list)
    lines = {
        "video": video_s * rates.video_per_second * rates.retake_factor,
        "reference_images": reference_images * rates.image_per_item,
        "voice": narration_s * rates.voice_per_second,
        "music": _music_cost(runtime if music_runtime_s is None else music_runtime_s, rates),
        "storyboard": sum(comic_pages(usual_panels(s.duration_s)) for s in shot_list)
        * rates.image_per_item,
        "sound_effects": len(shot_list) * SFX_PER_SHOT * rates.sfx_per_item,
        "quality_review": _review_cost(runtime, len(shot_list), rates),
        "writing_and_review": rates.llm_flat + len(shot_list) * rates.llm_per_shot,
    }
    lines = {k: round(v, 2) for k, v in lines.items()}
    return CostEstimate(
        total_usd=round(sum(lines.values()), 2),
        lines=lines,
        shots=len(shot_list),
        runtime_s=runtime,
    )


def check_budget(estimate: CostEstimate, budget_cap_usd: float | None) -> list[str]:
    """Return problems if the estimate exceeds the brief's budget cap."""
    if budget_cap_usd is None:
        return ["No budget cap is set; approve the estimate to set one."]
    if estimate.total_usd > budget_cap_usd:
        return [f"Estimated ${estimate.total_usd:,.2f} exceeds the ${budget_cap_usd:,.2f} cap."]
    return []

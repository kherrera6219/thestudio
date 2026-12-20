"""Per-production cost estimate and the approval gate.

The Line Producer prices a plan before anything is generated. The person
approves that estimate together with the brief, as theFactory's operator
approves the SOW and its spend cap. Rates come from configuration because
provider prices change; nothing here hard-codes a provider's price.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .shots import Scene


@dataclass(frozen=True, slots=True)
class Rates:
    """USD prices used for an estimate. All values come from configuration."""

    video_per_second: float = 0.0
    xai_video_per_second: float = 0.0  # Grok Imagine, the second video model (PR 11)
    image_per_item: float = 0.0
    voice_per_second: float = 0.0
    music_per_second: float = 0.0
    llm_flat: float = 0.0
    sfx_per_item: float = 0.0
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
SHOT_SECONDS = 6.0  # typical generated clip length
DIALOGUE_SHARE = 0.5  # share of runtime with voice
REFERENCE_IMAGES_PER_CHARACTER = 3  # front, side and expression sheet
REFERENCE_IMAGES_PER_LOCATION = 2
SFX_PER_SHOT = 1
# Video models bill whole clip lengths: Veo makes 4, 6 or 8 s clips, and always
# 8 s when the shot sends reference images (characters, locations).
BILLED_CLIP_SECONDS = (4.0, 6.0, 8.0)


def billed_clip_seconds(duration_s: float, *, with_references: bool) -> float:
    """The seconds a provider bills for one shot's clip."""
    if with_references:
        return BILLED_CLIP_SECONDS[-1]
    wanted = max(0.0, float(duration_s or 0))
    for allowed in BILLED_CLIP_SECONDS:
        if wanted <= allowed:
            return allowed
    return BILLED_CLIP_SECONDS[-1]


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
    shots = max(1, round(runtime / SHOT_SECONDS)) if runtime else 0
    references = (
        max(0, characters) * REFERENCE_IMAGES_PER_CHARACTER
        + max(0, locations) * REFERENCE_IMAGES_PER_LOCATION
    )
    video_s = shots * BILLED_CLIP_SECONDS[-1] if references else runtime
    lines = {
        "video": video_s * rates.video_per_second * rates.retake_factor,
        "reference_images": references * rates.image_per_item,
        "storyboard": shots * rates.image_per_item,
        "voice": runtime * DIALOGUE_SHARE * rates.voice_per_second,
        "music": runtime * rates.music_per_second,
        "sound_effects": shots * SFX_PER_SHOT * rates.sfx_per_item,
        "quality_review": runtime * rates.retake_factor * rates.qc_per_second,
        "writing_and_review": rates.llm_flat,
    }
    lines = {k: round(v, 2) for k, v in lines.items()}
    return CostEstimate(
        total_usd=round(sum(lines.values()), 2), lines=lines, shots=shots, runtime_s=runtime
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
    video_s = sum(
        billed_clip_seconds(s.duration_s, with_references=reference_images > 0) for s in shot_list
    )
    lines = {
        "video": video_s * rates.video_per_second * rates.retake_factor,
        "reference_images": reference_images * rates.image_per_item,
        "voice": narration_s * rates.voice_per_second,
        "music": (runtime if music_runtime_s is None else music_runtime_s)
        * rates.music_per_second,
        "storyboard": len(shot_list) * rates.image_per_item,
        "sound_effects": len(shot_list) * SFX_PER_SHOT * rates.sfx_per_item,
        "quality_review": runtime * rates.retake_factor * rates.qc_per_second,
        "writing_and_review": rates.llm_flat,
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
        return [
            f"Estimated ${estimate.total_usd:,.2f} exceeds the ${budget_cap_usd:,.2f} cap."
        ]
    return []

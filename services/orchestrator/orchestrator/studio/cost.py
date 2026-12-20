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
    image_per_item: float = 0.0
    voice_per_second: float = 0.0
    music_per_second: float = 0.0
    llm_flat: float = 0.0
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
    dialogue_s = sum(s.duration_s for s in shot_list if s.dialogue.strip())
    lines = {
        "video": runtime * rates.video_per_second * rates.retake_factor,
        "reference_images": reference_images * rates.image_per_item,
        "voice": dialogue_s * rates.voice_per_second,
        "music": (runtime if music_runtime_s is None else music_runtime_s)
        * rates.music_per_second,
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

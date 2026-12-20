"""Production tiers: Short, Episode, Feature.

The studio counterpart of ``build_tiers.py``. A tier sets the runtime range,
the default deliverable shapes, how many review rounds the Producer plans,
and the ``DepthMode`` the existing pipeline already understands.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Final


@dataclass(frozen=True, slots=True)
class ProductionTier:
    key: str
    label: str
    min_runtime_s: int
    max_runtime_s: int | None
    default_aspect_ratios: tuple[str, ...]
    review_rounds: int
    depth_mode: str


PRODUCTION_TIERS: Final[dict[str, ProductionTier]] = {
    "short": ProductionTier(
        key="short",
        label="Short",
        min_runtime_s=15,
        max_runtime_s=180,
        default_aspect_ratios=("9:16", "16:9"),
        review_rounds=1,
        depth_mode="SPRINT",
    ),
    "episode": ProductionTier(
        key="episode",
        label="Episode",
        min_runtime_s=180,
        max_runtime_s=1800,
        default_aspect_ratios=("16:9", "9:16"),
        review_rounds=2,
        depth_mode="PRODUCTION",
    ),
    "feature": ProductionTier(
        key="feature",
        label="Feature",
        min_runtime_s=1800,
        max_runtime_s=None,
        default_aspect_ratios=("16:9",),
        review_rounds=3,
        depth_mode="REGULATED",
    ),
}

DEFAULT_TIER: Final[str] = "short"

_SHORT_RE = re.compile(
    r"\b(short|shorts|tiktok|reels?|vertical|9:16|clip|teaser|promo|ad|commercial)\b",
    re.IGNORECASE,
)
_EPISODE_RE = re.compile(
    r"\b(episode|series|web\s*series|youtube\s+video|documentary\s+short|explainer\s+video)\b",
    re.IGNORECASE,
)
_FEATURE_RE = re.compile(
    r"\b(feature(?:[\s-]+length)?|full[\s-]+(?:length\s+)?(?:film|movie)|"
    r"theatrical|feature\s+film)\b",
    re.IGNORECASE,
)


def normalize_tier(value: str | None) -> str | None:
    """Map a label or alias to a canonical tier key, or ``None``."""
    raw = str(value or "").strip().lower()
    if not raw:
        return None
    if raw in PRODUCTION_TIERS:
        return raw
    aliases = {
        "social": "short",
        "social short": "short",
        "short-form": "short",
        "short form": "short",
        "web episode": "episode",
        "long-form": "episode",
        "long form": "episode",
        "film": "feature",
        "movie": "feature",
        "full film": "feature",
    }
    return aliases.get(raw)


def tier_for_runtime(runtime_s: float | int | None) -> str:
    """Pick the tier whose runtime range contains ``runtime_s``."""
    if runtime_s is None or runtime_s <= 0:
        return DEFAULT_TIER
    for tier in PRODUCTION_TIERS.values():
        upper = tier.max_runtime_s
        if runtime_s >= tier.min_runtime_s and (upper is None or runtime_s < upper):
            return tier.key
    return DEFAULT_TIER  # shorter than the shortest tier's minimum


def detect_tier_from_text(text: str | None) -> str | None:
    """Return a tier only when the text names one clearly; longest format wins."""
    body = str(text or "")
    if _FEATURE_RE.search(body):
        return "feature"
    if _EPISODE_RE.search(body):
        return "episode"
    if _SHORT_RE.search(body):
        return "short"
    return None


def resolve_tier(
    *,
    explicit: str | None = None,
    runtime_s: float | int | None = None,
    text: str | None = None,
) -> str:
    """Resolve a tier: an explicit choice, then the runtime, then the text, then the default."""
    tier = normalize_tier(explicit)
    if tier:
        return tier
    if runtime_s:
        return tier_for_runtime(runtime_s)
    return detect_tier_from_text(text) or DEFAULT_TIER


def tier_clarifying_question() -> dict[str, Any]:
    """The Producer's structured tier question, in the PM chat question shape."""
    return {
        "id": "production_tier",
        "question": "How long should the finished video be?",
        "recommended_default": "Short (Recommended) — 15 seconds to 3 minutes, vertical and wide cuts",
        "options": [
            "Short (Recommended) — 15 seconds to 3 minutes, vertical and wide cuts",
            "Episode — 3 to 30 minutes, chapters, thumbnail and cutdowns",
            "Feature — 30 minutes and up, act-by-act review",
        ],
        "impact": (
            "Sets the runtime, the number of shots, the review rounds and the cost estimate."
        ),
    }

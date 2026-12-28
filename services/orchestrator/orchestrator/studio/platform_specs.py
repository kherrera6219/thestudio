"""Delivery specs per platform and a technical check for rendered masters.

Platforms change their limits often, so maximum durations are left as
``None`` (not enforced) unless set from configuration. Shape, resolution,
frame rate and loudness are house standards the studio controls.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Final


@dataclass(frozen=True, slots=True)
class PlatformSpec:
    key: str
    label: str
    aspect_ratio: str
    width: int
    height: int
    fps: int = 30
    target_lufs: float = -14.0
    captions_required: bool = True
    max_duration_s: int | None = None


PLATFORM_SPECS: Final[dict[str, PlatformSpec]] = {
    "tiktok": PlatformSpec("tiktok", "TikTok", "9:16", 1080, 1920),
    "youtube_shorts": PlatformSpec("youtube_shorts", "YouTube Shorts", "9:16", 1080, 1920),
    "instagram_reels": PlatformSpec("instagram_reels", "Instagram Reels", "9:16", 1080, 1920),
    "facebook_reels": PlatformSpec("facebook_reels", "Facebook Reels", "9:16", 1080, 1920),
    "youtube": PlatformSpec("youtube", "YouTube", "16:9", 1920, 1080),
    "facebook": PlatformSpec("facebook", "Facebook video", "16:9", 1920, 1080),
    "film_master": PlatformSpec(
        "film_master",
        "Film master",
        "16:9",
        3840,
        2160,
        fps=24,
        target_lufs=-24.0,
        captions_required=False,
    ),
}

_ALIASES: Final[dict[str, str]] = {
    "shorts": "youtube_shorts",
    "reels": "instagram_reels",
    "instagram": "instagram_reels",
    "yt": "youtube",
    "fb": "facebook",
    "facebook_video": "facebook",
    "film": "film_master",
}


def get_platform_spec(key: str, *, overrides: dict[str, Any] | None = None) -> PlatformSpec:
    """Return a platform's spec, optionally with configured overrides applied."""
    raw = str(key or "").strip().lower().replace(" ", "_").replace("-", "_")
    spec = PLATFORM_SPECS[_ALIASES.get(raw, raw)]
    if overrides:
        allowed = {k: v for k, v in overrides.items() if k in PlatformSpec.__dataclass_fields__}
        spec = replace(spec, **allowed)
    return spec


def aspect_ratios_for(platforms: list[str]) -> list[str]:
    """Distinct aspect ratios needed to cover ``platforms``, in first-seen order."""
    seen: list[str] = []
    for key in platforms:
        ratio = get_platform_spec(key).aspect_ratio
        if ratio not in seen:
            seen.append(ratio)
    return seen


def check_master(
    platform: str,
    *,
    width: int,
    height: int,
    duration_s: float,
    fps: float | None = None,
    integrated_lufs: float | None = None,
    has_captions: bool | None = None,
    lufs_tolerance: float = 1.0,
) -> list[str]:
    """Return human-readable problems with a rendered master; empty means it passes."""
    spec = get_platform_spec(platform)
    issues: list[str] = []
    if (width, height) != (spec.width, spec.height):
        issues.append(
            f"{spec.label}: resolution {width}x{height}, expected {spec.width}x{spec.height}"
        )
    if duration_s <= 0:
        issues.append(f"{spec.label}: duration must be positive")
    elif spec.max_duration_s is not None and duration_s > spec.max_duration_s:
        issues.append(f"{spec.label}: duration {duration_s:.1f}s exceeds {spec.max_duration_s}s")
    if fps is not None and abs(fps - spec.fps) > 0.01:
        issues.append(f"{spec.label}: frame rate {fps:g}, expected {spec.fps}")
    if integrated_lufs is not None and abs(integrated_lufs - spec.target_lufs) > lufs_tolerance:
        issues.append(
            f"{spec.label}: loudness {integrated_lufs:.1f} LUFS, "
            f"expected {spec.target_lufs:.1f} ±{lufs_tolerance:g}"
        )
    if spec.captions_required and has_captions is False:
        issues.append(f"{spec.label}: captions are required")
    return issues

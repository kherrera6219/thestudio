"""Color matching between shots of one place (the Colorist's step).

Each generated clip comes back with slightly different exposure and white balance.
Clips that share a ``look_group`` (one scene, one location) are measured and moved
part of the way toward the group's middle value. Small drifts are left alone, and a
shot that is very different is treated as deliberate (night, a flash) and not touched.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from statistics import fmean, median

_STAT = re.compile(r"lavfi\.signalstats\.([YUV])AVG=(-?\d+(?:\.\d+)?)")

# How much of the drift to remove; the rest keeps the shots from looking flattened.
STRENGTH = 0.6


@dataclass(frozen=True, slots=True)
class Limits:
    """In 8-bit steps: below ``ignore_under`` nobody sees it, above ``ignore_over`` it is meant."""

    ignore_under: float
    ignore_over: float
    largest_shift: float


LUMA = Limits(ignore_under=4, ignore_over=45, largest_shift=12)
CHROMA = Limits(ignore_under=2, ignore_over=20, largest_shift=6)


@dataclass(frozen=True, slots=True)
class Shift:
    y: int = 0
    u: int = 0
    v: int = 0

    def __bool__(self) -> bool:
        return bool(self.y or self.u or self.v)

    def filter(self) -> str:
        """The FFmpeg filter that applies this shift, kept inside video range."""
        parts = [
            f"{plane}='clip(val{value:+d},minval,maxval)'"
            for plane, value in (("y", self.y), ("u", self.u), ("v", self.v))
            if value
        ]
        return "lutyuv=" + ":".join(parts)


NO_SHIFT = Shift()


def stats_command(
    path: str, *, in_s: float, duration_s: float, ffmpeg: str = "ffmpeg"
) -> list[str]:
    """The FFmpeg argv that prints average Y, U and V for two small frames a second."""
    return [
        ffmpeg,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{max(0.0, in_s):.3f}",
        "-t",
        f"{duration_s:.3f}",
        "-protocol_whitelist",
        "file",
        "-i",
        path,
        "-an",
        "-vf",
        "fps=2,scale=160:-2,format=yuv420p,signalstats,metadata=mode=print:file=-",
        "-f",
        "null",
        "-",
    ]


def parse_stats(stdout: str) -> tuple[float, float, float] | None:
    """The clip's average Y, U and V, or None when nothing was measured."""
    planes: dict[str, list[float]] = {"Y": [], "U": [], "V": []}
    for plane, value in _STAT.findall(stdout or ""):
        planes[plane].append(float(value))
    if not all(planes.values()):
        return None
    return fmean(planes["Y"]), fmean(planes["U"]), fmean(planes["V"])


def _toward(value: float, target: float, limits: Limits) -> int:
    drift = target - value
    if abs(drift) < limits.ignore_under:
        return 0
    return round(max(-limits.largest_shift, min(limits.largest_shift, drift * STRENGTH)))


def plan_shifts(
    groups: Sequence[str], stats: Mapping[int, tuple[float, float, float]]
) -> dict[int, Shift]:
    """The shift for each clip index. ``groups[i]`` is clip ``i``'s look group ("" = alone)."""
    members: dict[str, list[int]] = {}
    for index, group in enumerate(groups):
        if group and index in stats:
            members.setdefault(group, []).append(index)
    shifts: dict[int, Shift] = {}
    for indexes in members.values():
        if len(indexes) < 2:
            continue
        y, u, v = (median(stats[i][plane] for i in indexes) for plane in range(3))
        for i in indexes:
            if (
                abs(stats[i][0] - y) > LUMA.ignore_over
                or abs(stats[i][1] - u) > CHROMA.ignore_over
                or abs(stats[i][2] - v) > CHROMA.ignore_over
            ):
                continue
            shift = Shift(
                _toward(stats[i][0], y, LUMA),
                _toward(stats[i][1], u, CHROMA),
                _toward(stats[i][2], v, CHROMA),
            )
            if shift:
                shifts[i] = shift
    return shifts

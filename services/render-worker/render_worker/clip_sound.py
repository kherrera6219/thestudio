"""The clips' own sound: one level for all of them, and no jump at a cut."""

from __future__ import annotations

from dataclasses import replace
from itertools import pairwise
from statistics import median
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from .timeline import Clip, RenderSpec

SAMPLE_RATE: Final[int] = 48_000
# Sound rises and falls this fast at a cut, so that no cut clicks.
CUT_FADE_S = 0.03
# At a cut the sound of a clip runs on this long under the next one, when there is footage
# left. Each clip has its own background noise, and a hard change of it is heard as a jump.
SOUND_TAIL_S = 0.3
AFTER_TAIL_FADE_S = 0.1
# A long film mixes too many streams for a difference that its music covers anyway.
MAX_TAILS = 60
# Clips are moved toward the middle one by at most this much: a quiet scene stays quiet.
MAX_LEVEL_DB = 12.0
# Below this a clip is as good as silent, and lifting it would only lift its noise.
QUIET_LUFS = -45.0


def level_clips(spec: RenderSpec, loudness: dict[int, float]) -> RenderSpec:
    """Bring the clips' own sound to one level. ``loudness`` is what was measured, by index.

    Each clip is made by itself, so one can be twice as loud as the next. The middle one
    sets the level; the whole film gets its loudness later.
    """
    heard = {n: value for n, value in loudness.items() if value > QUIET_LUFS}
    if len(heard) < 2:
        return spec
    level = median(heard.values())
    return replace(
        spec,
        clips=tuple(
            replace(
                clip,
                gain_db=round(max(-MAX_LEVEL_DB, min(MAX_LEVEL_DB, level - heard[n])), 1),
            )
            if n in heard
            else clip
            for n, clip in enumerate(spec.clips)
        ),
    )


def sound_tails(clips: tuple[Clip, ...]) -> dict[int, float]:
    """How long the sound of each clip runs on under the next one."""
    if len(clips) > MAX_TAILS:
        return {}
    return {
        n: tail
        for n, (clip, after) in enumerate(pairwise(clips))
        if clip.has_audio
        and not clip.still
        and after.enter == "cut"
        and (tail := round(min(SOUND_TAIL_S, clip.spare_s, after.duration_s / 2), 3)) > CUT_FADE_S
    }


def mix_tails(spec: RenderSpec, sources: dict[int, int]) -> list[str]:
    """Lay the tails under the joined clips: [ajoined] becomes [acat]."""
    tails = sound_tails(spec.clips)
    filters: list[str] = []
    start = 0.0
    for n, clip in enumerate(spec.clips):
        start += clip.duration_s
        if n not in tails:
            continue
        gain = f"volume={clip.gain_db:g}dB," if clip.gain_db else ""
        filters.append(
            f"[{sources[n]}:a]atrim=start={clip.in_s + clip.duration_s:.3f}"
            f":duration={tails[n]:.3f},asetpts=PTS-STARTPTS,aresample={SAMPLE_RATE},{gain}"
            f"aformat=channel_layouts=stereo,afade=t=out:d={tails[n]:.3f},"
            f"adelay={round(start * 1000)}:all=1[t{n}]"
        )
    labels = "".join(f"[t{n}]" for n in tails)
    filters.append(
        f"[ajoined]{labels}amix=inputs={len(tails) + 1}:duration=first:normalize=0[acat]"
    )
    return filters


def clip_sound(clip: Clip, src: int, n: int, *, after_tail: bool, has_tail: bool) -> str:
    if clip.has_audio and not clip.still:
        gain = f"volume={clip.gain_db:g}dB," if clip.gain_db else ""
        fade_in = AFTER_TAIL_FADE_S if after_tail else CUT_FADE_S
        fade_out = max(0.0, clip.duration_s - CUT_FADE_S)
        # With a tail the sound goes on, so it does not fall at the cut.
        fall = "" if has_tail else f",afade=t=out:st={fade_out:.3f}:d={CUT_FADE_S:g}"
        return (
            f"[{src}:a]atrim=start={clip.in_s:.3f}:duration={clip.duration_s:.3f},"
            f"asetpts=PTS-STARTPTS,aresample={SAMPLE_RATE},{gain}"
            f"aformat=channel_layouts=stereo,apad=whole_dur={clip.duration_s:.3f},"
            f"afade=t=in:d={fade_in:g}{fall}[a{n}]"
        )
    return f"anullsrc=r={SAMPLE_RATE}:cl=stereo,atrim=duration={clip.duration_s:.3f}[a{n}]"

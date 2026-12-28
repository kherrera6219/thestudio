"""assemble.py: one master from its clips, sounds and captions."""

from __future__ import annotations

import subprocess  # nosec B404 - only its types; work.py runs the tools
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from . import c2pa_sign, clip_sound, color, measure, sidecars, timeline, tools


def _referenced(spec: dict[str, Any]) -> set[str]:
    names = {str(c.get("name")) for c in spec.get("clips") or [] if isinstance(c, dict)}
    names |= {str(v.get("name")) for v in spec.get("voice") or [] if isinstance(v, dict)}
    if isinstance(spec.get("music"), dict):
        names.add(str(spec["music"].get("name")))
    return names


def _match_colors(
    spec: timeline.RenderSpec, inputs_dir: Path, folder: str, ffmpeg: str
) -> tuple[timeline.RenderSpec, int]:
    """Even out color between clips of one look group. Returns the spec and clips changed.

    A clip that cannot be measured is left as it is: matching never stops a render.
    """
    groups = ["" if clip.still else clip.look_group for clip in spec.clips]
    stats: dict[int, tuple[float, float, float]] = {}
    for index, clip in enumerate(spec.clips):
        if not groups[index] or groups.count(groups[index]) < 2:
            continue
        argv = color.stats_command(
            str(inputs_dir / clip.name),
            in_s=clip.in_s,
            duration_s=clip.duration_s,
            ffmpeg=ffmpeg,
        )
        try:
            done = tools.run_tool(argv, timeout_s=120, max_file_bytes=10_000_000, cwd=folder)
        except subprocess.TimeoutExpired:
            continue
        measured = color.parse_stats(done.stdout) if done.returncode == 0 else None
        if measured:
            stats[index] = measured
    shifts = color.plan_shifts(groups, stats)
    clips = tuple(
        replace(clip, shift=shifts.get(index, clip.shift)) for index, clip in enumerate(spec.clips)
    )
    return replace(spec, clips=clips), len(shifts)


def _level_sound(
    spec: timeline.RenderSpec, inputs_dir: Path, folder: str, ffmpeg: str
) -> tuple[timeline.RenderSpec, int]:
    """Bring the clips' own sound to one level. Returns the spec and the clips changed.

    Like the color matching, a clip that cannot be measured is left as it is.
    """
    heard = [n for n, clip in enumerate(spec.clips) if clip.has_audio and not clip.still]
    if len(heard) < 2:
        return spec, 0
    loudness: dict[int, float] = {}
    for index in heard:
        clip = spec.clips[index]
        argv = measure.loudness_command(
            str(inputs_dir / clip.name), ffmpeg=ffmpeg, in_s=clip.in_s, duration_s=clip.duration_s
        )
        try:
            done = tools.run_tool(argv, timeout_s=120, max_file_bytes=10_000_000, cwd=folder)
        except subprocess.TimeoutExpired:
            continue
        found = measure.parse_loudness(done.stderr) if done.returncode == 0 else {}
        if (value := found.get("integrated_lufs")) is not None:
            loudness[index] = value
    levelled = clip_sound.level_clips(spec, loudness)
    return levelled, sum(1 for clip in levelled.clips if clip.gain_db)


def _measure_mix(
    spec: timeline.RenderSpec, inputs_dir: Path, folder: str, ffmpeg: str
) -> timeline.Loudness | None:
    """How loud the mix is before the render. None (no sound, or no reading) means that
    the render sets the loudness as it goes, in one pass."""
    if timeline.is_silent(spec):
        return None
    cfg = tools.limits()
    argv = timeline.loudness_pass_command(
        spec, inputs_dir=str(inputs_dir), ffmpeg=ffmpeg, threads=cfg["threads"]
    )
    done = tools.run_tool(argv, timeout_s=cfg["timeout_s"], max_file_bytes=10_000_000, cwd=folder)
    found = measure.parse_loudnorm(done.stderr) if done.returncode == 0 else None
    return timeline.Loudness(**found) if found else None


def render_in(
    folder: str,
    inputs_dir: Path,
    names: list[str],
    raw_spec: dict[str, Any],
    *,
    max_output_bytes: int,
) -> tuple[dict[str, Any], Path]:
    """Probe the staged inputs, run FFmpeg and measure the master. Returns (summary, master path)."""
    found = tools.installed()
    cfg = tools.limits()
    missing = sorted(_referenced(raw_spec) - set(names))
    if missing:
        raise HTTPException(status_code=422, detail=f"missing inputs: {', '.join(missing)}")
    started = time.monotonic()
    probes: dict[str, dict[str, Any]] = {}
    for name in names:
        out = tools.run_tool(
            measure.probe_command(str(inputs_dir / name), ffprobe=str(found["ffprobe"])),
            timeout_s=60,
            max_file_bytes=10_000_000,
            cwd=folder,
        )
        probes[name] = measure.parse_probe(out.stdout)
        if not probes[name]["has_video"] and not probes[name]["has_audio"]:
            raise HTTPException(status_code=422, detail=f"input {name} is not a media file")
    try:
        spec = timeline.parse_spec(raw_spec, probes)
    except timeline.SpecError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    for clip in spec.clips:
        if not probes[clip.name]["has_video"]:
            raise HTTPException(status_code=422, detail=f"clip {clip.name} has no picture")
    spec, color_matched = _match_colors(spec, inputs_dir, folder, str(found["ffmpeg"]))
    spec, sound_levelled = _level_sound(spec, inputs_dir, folder, str(found["ffmpeg"]))
    captions_srt = sidecars.srt(spec.captions)
    captions_path = str(Path(folder) / "captions.srt")
    Path(captions_path).write_text(captions_srt, encoding="utf-8")
    chapters_path = None
    if spec.chapters:
        chapters_path = str(Path(folder) / "chapters.txt")
        Path(chapters_path).write_text(
            sidecars.ffmetadata(spec.chapters, spec.duration_s), encoding="utf-8"
        )
    output = Path(folder) / "master.mp4"
    output.unlink(missing_ok=True)
    argv = timeline.build_command(
        spec,
        inputs_dir=str(inputs_dir),
        output_path=str(output),
        captions_path=captions_path,
        chapters_path=chapters_path,
        ffmpeg=str(found["ffmpeg"]),
        max_output_bytes=max_output_bytes,
        threads=cfg["threads"],
        loudness=_measure_mix(spec, inputs_dir, folder, str(found["ffmpeg"])),
    )
    try:
        done = tools.run_tool(
            argv, timeout_s=cfg["timeout_s"], max_file_bytes=max_output_bytes, cwd=folder
        )
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(status_code=504, detail="render timed out") from exc
    if done.returncode != 0 or not output.exists():
        raise HTTPException(status_code=500, detail=f"ffmpeg failed: {done.stderr[-800:]}")
    tags = raw_spec.get("metadata")
    title = str(tags.get("title") or "") if isinstance(tags, dict) else ""
    raw_c2pa = raw_spec.get("c2pa")
    signing = (
        c2pa_sign.sign_file(output, raw_c2pa, title)
        if isinstance(raw_c2pa, dict)
        else {"signed": False, "reason": "no c2pa block in the spec"}
    )
    probe = measure.parse_probe(
        tools.run_tool(
            measure.probe_command(str(output), ffprobe=str(found["ffprobe"])),
            timeout_s=60,
            max_file_bytes=10_000_000,
            cwd=folder,
        ).stdout
    )
    loud = measure.parse_loudness(
        tools.run_tool(
            measure.loudness_command(str(output), ffmpeg=str(found["ffmpeg"])),
            timeout_s=cfg["timeout_s"],
            max_file_bytes=10_000_000,
            cwd=folder,
        ).stderr
    )
    return {
        "mime_type": "video/mp4",
        "bytes": output.stat().st_size,
        "captions_srt": captions_srt,
        "captions_burned": bool(spec.burn_captions and spec.captions),
        "chapters": len(spec.chapters),
        "measurements": {**probe, **loud},
        "planned_duration_s": spec.duration_s,
        "render_seconds": round(time.monotonic() - started, 2),
        "c2pa": signing,
        "color_matched": color_matched,
        "sound_levelled": sound_levelled,
    }, output

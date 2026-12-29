"""Measure media with ffprobe and FFmpeg's EBU R128 scanner (build-out PR 7)."""

from __future__ import annotations

import json
import math
import re
from typing import Any

# Twelve frames are enough to judge the pacing of a finished cut.
MAX_KEYFRAMES = 16
# The last instants of a file may hold no picture of their own.
LAST_PICTURE_S = 0.1
SMALL_VIDEO_WIDTH = 640
# Longer films are judged by their pictures. A request to Gemini holds 20 MB in all.
MAX_SMALL_VIDEO_S = 300.0
MAX_SMALL_VIDEO_BYTES = 12_000_000

_LUFS = re.compile(r"I:\s+(-?\d+(?:\.\d+)?)\s+LUFS")
_PEAK = re.compile(r"Peak:\s+(-?\d+(?:\.\d+)?)\s+dBFS")


def probe_command(path: str, *, ffprobe: str = "ffprobe") -> list[str]:
    """The ffprobe argv for ``path`` (JSON streams and format)."""
    return [
        ffprobe,
        "-v",
        "error",
        "-protocol_whitelist",
        "file",
        "-print_format",
        "json",
        "-show_streams",
        "-show_format",
        "-show_chapters",
        path,
    ]


def loudness_command(
    path: str, *, ffmpeg: str = "ffmpeg", in_s: float = 0.0, duration_s: float | None = None
) -> list[str]:
    """The FFmpeg argv that prints the EBU R128 summary for ``path``, or for a part of it."""
    part = [] if duration_s is None else ["-ss", f"{in_s:.3f}", "-t", f"{duration_s:.3f}"]
    return [
        ffmpeg,
        "-nostdin",
        "-hide_banner",
        "-nostats",
        "-protocol_whitelist",
        "file",
        *part,
        "-i",
        path,
        "-map",
        "0:a:0",
        "-af",
        "ebur128=peak=true",
        "-f",
        "null",
        "-",
    ]


def _rate(text: Any) -> float | None:
    raw = str(text or "")
    if "/" in raw:
        num, _, den = raw.partition("/")
        try:
            return round(float(num) / float(den), 3) if float(den) else None
        except ValueError:
            return None
    try:
        return float(raw) if raw else None
    except ValueError:
        return None


def parse_probe(stdout: str) -> dict[str, Any]:
    """Summarize ffprobe JSON: size, rate, duration and which streams exist."""
    try:
        data = json.loads(stdout or "{}")
    except json.JSONDecodeError:
        data = {}
    streams = data.get("streams") if isinstance(data, dict) else None
    streams = streams if isinstance(streams, list) else []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = data.get("format") if isinstance(data, dict) else None
    fmt = fmt if isinstance(fmt, dict) else {}
    duration = None
    for source in (fmt.get("duration"), (video or {}).get("duration")):
        if source is None:
            continue
        try:
            duration = round(float(source), 3)
            break
        except TypeError, ValueError:
            continue
    chapters = data.get("chapters") if isinstance(data, dict) else None
    chapters = chapters if isinstance(chapters, list) else []
    fmt_tags = fmt.get("tags")
    return {
        "chapters": [
            {
                "start_s": round(float(c.get("start_time") or 0), 3),
                "title": str((c.get("tags") or {}).get("title") or "")[:100],
            }
            for c in chapters
            if isinstance(c, dict)
        ],
        "has_video": video is not None,
        "has_audio": audio is not None,
        "width": int(video["width"]) if video and video.get("width") else None,
        "height": int(video["height"]) if video and video.get("height") else None,
        "fps": _rate((video or {}).get("avg_frame_rate") or (video or {}).get("r_frame_rate")),
        "video_codec": (video or {}).get("codec_name"),
        "audio_codec": (audio or {}).get("codec_name"),
        "duration_s": duration,
        "format": fmt.get("format_name"),
        "tags": {
            str(k).lower(): str(v)[:500]
            for k, v in (fmt_tags if isinstance(fmt_tags, dict) else {}).items()
        },
    }


def parse_loudness(stderr: str) -> dict[str, float | None]:
    """Read integrated loudness and true peak from the ebur128 summary."""
    text = stderr or ""
    summary = text[text.rfind("Summary:") :] if "Summary:" in text else text
    lufs = _LUFS.findall(summary)
    peak = _PEAK.findall(summary)
    return {
        "integrated_lufs": float(lufs[-1]) if lufs else None,
        "true_peak_db": float(peak[-1]) if peak else None,
    }


def parse_loudnorm(stderr: str) -> dict[str, float] | None:
    """Read what loudnorm measured in its first pass; None when any number is missing."""
    text = stderr or ""
    try:
        data = json.loads(text[text.rindex("{") : text.rindex("}") + 1])
        found = {
            name: float(data[key])
            for name, key in (
                ("integrated", "input_i"),
                ("true_peak", "input_tp"),
                ("range", "input_lra"),
                ("threshold", "input_thresh"),
                ("offset", "target_offset"),
            )
        }
    except KeyError, TypeError, ValueError:
        return None
    return found if all(math.isfinite(v) for v in found.values()) else None


def frame_command(
    path: str, at_s: float, out: str, *, max_width: int = 512, ffmpeg: str = "ffmpeg"
) -> list[str]:
    """The FFmpeg argv that saves one JPEG frame of ``path`` at ``at_s`` seconds."""
    return [
        ffmpeg,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{max(0.0, at_s):.3f}",
        "-protocol_whitelist",
        "file",
        "-i",
        path,
        "-frames:v",
        "1",
        "-vf",
        f"scale='min({int(max_width)},iw)':-2",
        "-q:v",
        "4",
        out,
    ]


def small_video_command(path: str, out: str, *, ffmpeg: str = "ffmpeg") -> list[str]:
    """The FFmpeg argv that saves a small copy with its sound, for a model to watch."""
    return [
        *(ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y"),
        *("-protocol_whitelist", "file", "-i", path, "-map", "0:v:0", "-map", "0:a:0?"),
        *("-vf", f"scale='min({SMALL_VIDEO_WIDTH},iw)':-2,format=yuv420p"),
        *("-c:v", "libx264", "-preset", "veryfast", "-crf", "28"),
        *("-c:a", "aac", "-ac", "1", "-b:a", "64k", "-map_metadata", "-1"),
        *("-movflags", "+faststart", out),
    ]


def audio_command(
    path: str, out: str, *, max_seconds: int = 600, ffmpeg: str = "ffmpeg"
) -> list[str]:
    """The FFmpeg argv that saves the first minutes of the sound as a small mono MP3."""
    return [
        ffmpeg,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-protocol_whitelist",
        "file",
        "-i",
        path,
        "-t",
        str(int(max_seconds)),
        "-map",
        "0:a:0",
        "-vn",
        "-ac",
        "1",
        "-b:a",
        "64k",
        "-f",
        "mp3",
        out,
    ]


def frames_at(duration_s: float | None, wanted: list[float]) -> list[float]:
    """The asked times, moved back to where the clip still has a picture."""
    last = max(0.0, float(duration_s or 0) - LAST_PICTURE_S)
    return [round(min(at, last), 3) for at in wanted[:MAX_KEYFRAMES]]


def keyframe_times(duration_s: float | None, count: int) -> list[float]:
    """Evenly spread sample times that skip the first and last instants."""
    count = max(1, min(int(count), MAX_KEYFRAMES))
    length = float(duration_s or 0)
    if length <= 0:
        return [0.0]
    return [round(length * (i + 1) / (count + 1), 3) for i in range(count)]

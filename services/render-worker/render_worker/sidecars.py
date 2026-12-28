"""The small text files beside a render: captions (SRT) and chapter markers (FFMETADATA)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .timeline import Caption, Marker


def _meta_escape(text: str) -> str:
    """Escape a value for an FFMETADATA file."""
    for ch in ("\\", "=", ";", "#"):
        text = text.replace(ch, "\\" + ch)
    return text


def ffmetadata(chapters: tuple[Marker, ...] | list[Marker], duration_s: float) -> str:
    """An FFMETADATA document with one chapter per marker, each ending at the next."""
    lines = [";FFMETADATA1"]
    for n, marker in enumerate(chapters):
        end = chapters[n + 1].start_s if n + 1 < len(chapters) else duration_s
        lines += [
            "[CHAPTER]",
            "TIMEBASE=1/1000",
            f"START={round(marker.start_s * 1000)}",
            f"END={round(end * 1000)}",
            f"title={_meta_escape(marker.title)}",
        ]
    return "\n".join(lines) + "\n"


def _ts(seconds: float) -> str:
    millis = round(seconds * 1000)
    hours, rest = divmod(millis, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, ms = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def srt(captions: tuple[Caption, ...] | list[Caption]) -> str:
    """Render captions as an SRT document."""
    blocks = []
    for index, cue in enumerate(captions, start=1):
        text = cue.text.replace("\r", "").strip()
        blocks.append(
            f"{index}\n{_ts(cue.start_s)} --> {_ts(max(cue.end_s, cue.start_s + 0.1))}\n{text}\n"
        )
    return "\n".join(blocks)

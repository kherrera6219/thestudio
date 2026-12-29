"""studio_editor_export.py: the film as a project for Premiere Pro or DaVinci Resolve.

One zip with every shot, line, effect and the score as files of their own, the captions, and
a timeline that puts them where the studio's cut has them (``studio/editor_xml.py``).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Final

from . import studio_render, studio_timeline
from .studio import edit, editor_xml
from .studio import timeline as rules
from .studio.editor_xml import Placed, Source
from .studio_export import Export, Media, safe_name

_HOW: Final[tuple[str, ...]] = (
    "HOW TO OPEN IT",
    "  1. Unpack this zip first.",
    "  2. Premiere Pro: File, Import, and pick Timeline.xml.",
    "     DaVinci Resolve: File, Import, Timeline, and pick Timeline.xml.",
    "  3. If it asks where the files are, point it to one of them in this folder. It finds the",
    "     others by itself.",
    "  4. Captions.srt can be dropped on the timeline as a caption or subtitle track.",
)
_SHORT_SIDE: Final[dict[str, int]] = {"720p": 720, "1080p": 1080, "4k": 2160}


def _extension(uri: str) -> str:
    return edit.input_name("x", uri).rsplit(".", 1)[-1]


def _size(asset: dict[str, Any]) -> tuple[int, int]:
    """The picture's size, as stored or as it was ordered; zeros when nobody knows."""
    if asset.get("width") and asset.get("height"):
        return int(asset["width"]), int(asset["height"])
    made = (asset.get("metadata") or {}).get("provider_metadata") or {}
    short = _SHORT_SIDE.get(str(made.get("resolution") or "").lower())
    wide, _, high = str(made.get("aspect_ratio") or "").partition(":")
    if not short or not wide.isdigit() or not high.isdigit() or not int(wide) * int(high):
        return 0, 0
    across, up = int(wide), int(high)
    long = round(short * max(across, up) / min(across, up) / 2) * 2
    return (long, short) if across > up else (short, long)


def _pictures(film: studio_render.Film, add: Callable[[str, str, str], str]) -> list[Placed]:
    by_id = {a["asset_id"]: a for a in film.assets}
    placed: list[Placed] = []
    clock = 0.0
    for number, item in enumerate(film.cut.items, start=1):
        asset = by_id.get(item.asset_id, {})
        name = add(f"Shots/{number:03d} {item.shot_id}", item.uri, "a shot as it was filmed")
        width, height = _size(asset)
        length = max(float(asset.get("duration_s") or 0), item.in_s + item.duration_s)
        source = Source(name, length, width, height, still=item.still)
        placed.append(Placed(source, clock, item.duration_s, item.in_s, item.enter, item.enter_s))
        clock = round(clock + item.duration_s, 3)
    return placed


def _sounds(
    film: studio_render.Film, spec: dict[str, Any], add: Callable[[str, str, str], str]
) -> list[list[Placed]]:
    """A track each for the lines, the effects and the score. ``spec`` says when and how loud."""
    cues = {cue["name"]: cue for cue in spec.get("voice") or []}
    length = film.cut.duration_s
    tracks: dict[str, list[Placed]] = {"voice": [], "sfx": []}
    for asset in film.voice:
        cue = cues[edit.input_name(asset["asset_id"], asset["uri"])]
        kind, label = str(asset["kind"]), "Line" if asset["kind"] == "voice" else "Effect"
        name = add(f"Sound/{label} {asset['shot_id']}", asset["uri"], "sound of a shot")
        seconds = float(asset.get("duration_s") or 0) or length - cue["start_s"]
        seconds = min(seconds, length - cue["start_s"])
        gain = float(cue.get("gain_db") or 0)
        tracks[kind].append(
            Placed(Source(name, seconds), cue["start_s"], seconds, levels=((0.0, gain),))
        )
    # Clips on one track can't overlap: a line that runs into the next one gets its own.
    laid = [track for kind in tracks.values() for track in _apart(kind)]
    if film.music is not None and (music := spec.get("music")):
        name = add("Sound/Music", film.music["uri"], "the score")
        laid.append(_score(name, float(film.music.get("duration_s") or 0) or length, length, music))
    return laid


def _apart(sounds: list[Placed]) -> list[list[Placed]]:
    tracks: list[list[Placed]] = []
    for sound in sorted(sounds, key=lambda s: s.start_s):
        for track in tracks:
            if track[-1].start_s + track[-1].duration_s <= sound.start_s:
                track.append(sound)
                break
        else:
            tracks.append([sound])
    return tracks


def _score(name: str, piece: float, length: float, music: dict[str, Any]) -> list[Placed]:
    """The score, repeated to the end of the film as the studio plays it."""
    levels = editor_xml.duck_levels(
        length, music["gain_db"], music.get("quiet_db", 0), music.get("quiet") or []
    )
    placed: list[Placed] = []
    start = 0.0
    while length - start > 0.05 and len(placed) < 200:
        seconds = min(piece, length - start)
        before = [db for at, db in levels if at <= start]
        inside = [(at - start, db) for at, db in levels if start < at < start + seconds]
        placed.append(
            Placed(
                Source(name, piece),
                round(start, 3),
                round(seconds, 3),
                levels=((0.0, before[-1]), *inside),
            )
        )
        start += seconds
    return placed


def _stamp(seconds: float) -> str:
    whole, millis = divmod(round(seconds * 1000), 1000)
    return f"{whole // 3600:02d}:{whole // 60 % 60:02d}:{whole % 60:02d},{millis:03d}"


def captions(cues: list[dict[str, Any]]) -> str:
    """The film's captions as an SRT file."""
    return "\n".join(
        f"{n}\n{_stamp(c['start_s'])} --> {_stamp(c['end_s'])}\n{c['text']}\n"
        for n, c in enumerate(cues, start=1)
    )


async def prepare(settings: Any, production_id: str) -> Export:
    """What the zip holds. Raises ``ProductionError`` before the film was cut once."""
    production, film = await studio_timeline.film_of(settings, production_id)
    title = str(production["title"])
    media: dict[str, Media] = {}

    def add(stem: str, uri: str, about: str) -> str:
        folder, _, name = stem.partition("/")
        full = f"{folder}/{safe_name(name, 'file')}.{_extension(uri)}"
        media[full] = Media(full, uri, about)
        return full

    platform = edit.masters_for(film.platforms)[0]
    cues = edit.caption_cues(film.cut)
    level = rules.music_of((production.get("metadata") or {}).get("timeline"))
    spec = edit.render_spec(
        film.cut,
        platform,
        cues=cues,
        music=film.music,
        voice=film.voice,
        music_level_db=level.level_db,
        duck=level.duck,
    )
    shots = _pictures(film, add)
    sequence = editor_xml.EditSequence(
        title, platform.width, platform.height, platform.fps, shots, _sounds(film, spec, add)
    )
    lost = editor_xml.missing_transitions(shots)
    if any(cue.get("skip_silence") for cue in spec.get("voice") or []):
        lost.append("A timed effect may start a moment late: the film skips the silence before it.")
    if any(not s.source.width for s in shots):
        lost.append("If a shot does not fill the frame, use Set to Frame Size on it.")
    return Export(
        folder=f"{safe_name(title)} for editors",
        media=list(media.values()),
        made_at=datetime.now(UTC).isoformat(timespec="seconds"),
        title=f"{title}: project for Premiere Pro and DaVinci Resolve",
        summary=[
            *_HOW,
            *(["", "DIFFERENT FROM THE FILM", *(f"  {x}" for x in lost)] if lost else []),
        ],
        texts=[
            ("Timeline.xml", editor_xml.build(sequence), "the cut (Final Cut Pro 7 XML)"),
            *([("Captions.srt", captions(cues), "captions")] if cues else []),
        ],
    )

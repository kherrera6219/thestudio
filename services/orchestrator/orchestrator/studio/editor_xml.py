"""The cut as a timeline for Premiere Pro and DaVinci Resolve. Pure.

Both read "Final Cut Pro 7 XML" (xmeml version 5). It says which file plays when; the files
lie beside it. Every shot, spoken line, effect and the score is its own clip, so everything
can be moved there. Times are whole frames of the sequence.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Final
from urllib.parse import quote
from xml.etree import ElementTree as ET  # nosec B405 - only writes

DUCK_RAMP_S: Final[float] = 0.4
# A shorter fade is a cut.
_MIN_FADE_S: Final[float] = 0.08


@dataclass(frozen=True, slots=True)
class Source:
    """One media file of the sequence. ``length_s`` is how much there is of it."""

    name: str
    length_s: float
    width: int = 0
    height: int = 0
    still: bool = False


@dataclass(frozen=True, slots=True)
class Placed:
    """A file on a track. ``levels`` are (seconds after its start, dB)."""

    source: Source
    start_s: float
    duration_s: float
    in_s: float = 0.0
    enter: str = "cut"
    enter_s: float = 0.0
    levels: tuple[tuple[float, float], ...] = ()


@dataclass(slots=True)
class EditSequence:
    """What the editor opens."""

    name: str
    width: int
    height: int
    fps: int
    picture: list[Placed]
    # Track after track: the lines, the effects and the score.
    sound: list[list[Placed]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _add(parent: ET.Element, tag: str, value: Any = None, **attributes: str) -> ET.Element:
    child = ET.SubElement(parent, tag, attributes)
    if value is not None:
        child.text = str(value)
    return child


class _Writer:
    def __init__(self, sequence: EditSequence) -> None:
        self.sequence = sequence
        self.files: dict[str, str] = {}
        self.items = 0

    def frames(self, seconds: float) -> int:
        return round(seconds * self.sequence.fps)

    def rate(self, parent: ET.Element) -> None:
        rate = _add(parent, "rate")
        _add(rate, "timebase", self.sequence.fps)
        _add(rate, "ntsc", "FALSE")

    def file(self, parent: ET.Element, source: Source, *, picture: bool) -> None:
        """The file in full the first time, then only its id."""
        if known := self.files.get(source.name):
            _add(parent, "file", id=known)
            return
        ident = self.files[source.name] = f"file-{len(self.files) + 1}"
        file = _add(parent, "file", id=ident)
        _add(file, "name", source.name.rsplit("/", 1)[-1])
        _add(file, "pathurl", quote(source.name))
        self.rate(file)
        _add(file, "duration", self.frames(source.length_s))
        media = _add(file, "media")
        if picture:
            about = _add(_add(media, "video"), "samplecharacteristics")
            if source.width and source.height:
                _add(about, "width", source.width)
                _add(about, "height", source.height)
        if not source.still:
            audio = _add(media, "audio")
            about = _add(audio, "samplecharacteristics")
            _add(about, "depth", 16)
            _add(about, "samplerate", 48000)
            _add(audio, "channelcount", 2)

    def clip(
        self, track: ET.Element, placed: Placed, kind: str, start: int, end: int, stop: int
    ) -> None:
        """One clip. ``start`` or ``end`` of -1 means that a fade says where it is."""
        self.items += 1
        item = _add(track, "clipitem", id=f"clipitem-{self.items}")
        _add(item, "name", placed.source.name.rsplit("/", 1)[-1])
        _add(item, "enabled", "TRUE")
        _add(item, "duration", self.frames(placed.source.length_s))
        self.rate(item)
        _add(item, "start", start)
        _add(item, "end", end)
        _add(item, "in", self.frames(placed.in_s))
        _add(item, "out", stop)
        if placed.source.still:
            _add(item, "stillframe", "TRUE")
        self.file(item, placed.source, picture=kind == "video")
        sourcetrack = _add(item, "sourcetrack")
        _add(sourcetrack, "mediatype", kind)
        _add(sourcetrack, "trackindex", 1)
        if kind == "video":
            self.scale(item, placed.source)
        elif placed.levels:
            self.levels(item, placed)

    def scale(self, item: ET.Element, source: Source) -> None:
        """Fill the frame, as the studio's own cut does."""
        if not source.width or not source.height:
            return
        wanted = max(self.sequence.width / source.width, self.sequence.height / source.height)
        if math.isclose(wanted, 1, abs_tol=0.002):
            return
        effect = self.effect(item, "Basic Motion", "basic", "motion", "video")
        parameter = self.parameter(effect, "Scale", "scale", 0, 1000)
        _add(parameter, "value", f"{wanted * 100:.2f}")

    def levels(self, item: ET.Element, placed: Placed) -> None:
        effect = self.effect(item, "Audio Levels", "audiolevels", "audiolevels", "audio")
        parameter = self.parameter(effect, "Level", "level", 0, 3.98107)
        gains = [(at, min(3.98107, 10 ** (db / 20))) for at, db in placed.levels]
        _add(parameter, "value", f"{gains[0][1]:.5f}")
        for at, gain in gains if len(gains) > 1 else []:
            key = _add(parameter, "keyframe")
            _add(key, "when", self.frames(placed.in_s + at))
            _add(key, "value", f"{gain:.5f}")

    def effect(self, item: ET.Element, name: str, ident: str, kind: str, media: str) -> ET.Element:
        effect = _add(_add(item, "filter"), "effect")
        for tag, value in (
            ("name", name),
            ("effectid", ident),
            ("effectcategory", kind),
            ("effecttype", kind),
            ("mediatype", media),
        ):
            _add(effect, tag, value)
        return effect

    def parameter(
        self, effect: ET.Element, name: str, ident: str, low: float, high: float
    ) -> ET.Element:
        parameter = _add(effect, "parameter")
        _add(parameter, "parameterid", ident)
        _add(parameter, "name", name)
        _add(parameter, "valuemin", low)
        _add(parameter, "valuemax", high)
        return parameter

    def fade(self, track: ET.Element, start: int, end: int, kind: str) -> None:
        item = _add(track, "transitionitem")
        _add(item, "start", start)
        _add(item, "end", end)
        _add(item, "alignment", "start")
        self.rate(item)
        effect = _add(item, "effect")
        names = {
            "video": ("Cross Dissolve", "Cross Dissolve", "Dissolve"),
            "audio": ("Cross Fade (+3dB)", "KGAudioTransCrossFade3dB", "Audio"),
        }
        name, ident, category = names[kind]
        _add(effect, "name", name)
        _add(effect, "effectid", ident)
        _add(effect, "effectcategory", category)
        _add(effect, "effecttype", "transition")
        _add(effect, "mediatype", kind)

    def main_track(self, track: ET.Element, kind: str) -> None:
        """The shots one after the other; a fade begins where the next shot starts."""
        shots = self.sequence.picture
        fades = [_fade_s(shots, n) for n in range(len(shots))] + [0.0]
        for n, shot in enumerate(shots):
            start, end = self.frames(shot.start_s), self.frames(shot.start_s + shot.duration_s)
            if fades[n]:
                self.fade(track, start, start + self.frames(fades[n]), kind)
            if kind == "audio" and shot.source.still:
                continue
            after = self.frames(fades[n + 1])
            stop = self.frames(shot.in_s) + end - start + after
            self.clip(track, shot, kind, -1 if fades[n] else start, -1 if after else end, stop)


def _fade_s(shots: Sequence[Placed], n: int) -> float:
    """How long shot ``n`` can really fade in: the one before it needs footage to run on."""
    if n == 0 or shots[n].enter != "fade":
        return 0.0
    before = shots[n - 1]
    spare = before.source.length_s - before.in_s - before.duration_s
    if before.source.still:
        spare = shots[n].enter_s
    seconds = min(shots[n].enter_s, spare)
    return seconds if seconds >= _MIN_FADE_S else 0.0


def missing_transitions(shots: Sequence[Placed]) -> list[str]:
    """Transitions of the film that this file can't carry, in words for a person."""
    lost = []
    for n, shot in enumerate(shots):
        if shot.enter == "black" and n:
            lost.append(f"Shot {n + 1} comes in through black in the film; here it is a cut.")
        elif shot.enter == "fade" and n and not _fade_s(shots, n):
            lost.append(f"Shot {n + 1} fades in; here it is a cut, for lack of footage before it.")
    return lost


def duck_levels(
    duration_s: float, base_db: float, quiet_db: float, quiet: Sequence[dict[str, float]]
) -> tuple[tuple[float, float], ...]:
    """The score's level over the film, as it goes down and up again around spoken lines."""
    points = [(0.0, base_db)]
    for span in quiet:
        points += [
            (max(0.0, span["start_s"] - DUCK_RAMP_S), base_db),
            (span["start_s"], quiet_db),
            (span["end_s"], quiet_db),
            (span["end_s"] + DUCK_RAMP_S, base_db),
        ]
    # From the start in order, the later of two at one moment, and none past the end.
    ordered = dict(points)
    return tuple((at, ordered[at]) for at in sorted(ordered) if at <= duration_s)


def build(sequence: EditSequence) -> str:
    """The XML text of ``sequence``."""
    writer = _Writer(sequence)
    root = ET.Element("xmeml", version="5")
    top = _add(root, "sequence", id="sequence-1")
    _add(top, "name", sequence.name)
    length = max((s.start_s + s.duration_s for s in sequence.picture), default=0.0)
    _add(top, "duration", writer.frames(length))
    writer.rate(top)
    media = _add(top, "media")
    video = _add(media, "video")
    about = _add(_add(video, "format"), "samplecharacteristics")
    writer.rate(about)
    _add(about, "width", sequence.width)
    _add(about, "height", sequence.height)
    _add(about, "pixelaspectratio", "square")
    writer.main_track(_add(video, "track"), "video")
    audio = _add(media, "audio")
    writer.main_track(_add(audio, "track"), "audio")
    for sounds in sequence.sound:
        track = _add(audio, "track")
        for sound in sounds:
            start = writer.frames(sound.start_s)
            frames = writer.frames(sound.duration_s)
            stop = writer.frames(sound.in_s) + frames
            writer.clip(track, sound, "audio", start, start + frames, stop)
    ET.indent(root)
    body = ET.tostring(root, encoding="unicode")
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n{body}\n'

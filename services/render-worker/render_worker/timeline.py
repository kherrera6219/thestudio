"""Turn a render spec into one FFmpeg command line (build-out PR 7).

Pure: no subprocesses, no files. The worker writes the inputs, probes them,
and passes what it learned here; this module only decides the filter graph.

The graph:
- every clip is trimmed to its slot, scaled to cover the frame, cropped to the
  exact size, set to the master's frame rate and given an audio track (silence
  when the clip has none), then all clips are concatenated in order, or faded over
  each other where the spec asks for it, without changing when any clip starts;
- the clips' own sound is brought to one level, with a very short fade at each cut;
- stills (a missing shot's storyboard frame) are looped for their slot;
- voice lines and sound effects are delayed to their start time, music is
  repeated if it is short and trimmed to the cut,
  lowered (more so while somebody speaks) and faded out, and everything is mixed;
- the mix is measured first, then moved to the platform's loudness target with one gain;
- captions, when asked for, are burned in from an SRT file;
- chapter markers (episodes, build-out PR 12) are written to an FFMETADATA file
  and mapped into the master.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from itertools import pairwise
from statistics import median
from typing import Any

from .color import NO_SHIFT, Shift

SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")
TAG_KEY = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
MAX_TAGS = 12
MAX_CHAPTERS = 200
MAX_CHAPTER_TITLE = 100
SAMPLE_RATE = 48000
MIN_SLOT_S = 0.2
TRANSITIONS = ("cut", "fade", "black")
MIN_TRANSITION_S = 0.08
# The music goes down and comes up again this fast around a spoken line.
RAMP_S = 0.4
MAX_QUIET = 400
# YouTube asks for 384 kbit/s stereo; FFmpeg's AAC encoder gains nothing past 320.
AUDIO_BITRATE = "320k"
LOUDNESS_RANGE = 11
# Sound rises and falls this fast at a cut, so that no cut clicks.
CUT_FADE_S = 0.03
# Clips are moved toward the middle one by at most this much: a quiet scene stays quiet.
MAX_LEVEL_DB = 6.0
# Below this a clip is as good as silent, and lifting it would only lift its noise.
QUIET_LUFS = -45.0


class SpecError(ValueError):
    """The render spec is incomplete or unsafe."""


@dataclass(frozen=True, slots=True)
class Clip:
    name: str
    duration_s: float
    in_s: float = 0.0
    still: bool = False
    has_audio: bool = False
    # Clips with the same non-empty value are color matched to each other.
    look_group: str = ""
    shift: Shift = NO_SHIFT
    # How the picture and sound come in: "cut", "fade" (over the clip before, which runs on
    # for ``enter_s``) or "black" (down to black and up again). The length stays the same.
    enter: str = "cut"
    enter_s: float = 0.0
    # Brings the clip's sound to the level of the others; 0 leaves it as it is.
    gain_db: float = 0.0


@dataclass(frozen=True, slots=True)
class Cue:
    name: str
    start_s: float
    gain_db: float = 0.0
    # Between these times (start, end) it plays at ``quiet_db`` instead.
    quiet: tuple[tuple[float, float], ...] = ()
    quiet_db: float = 0.0


@dataclass(frozen=True, slots=True)
class Caption:
    start_s: float
    end_s: float
    text: str


@dataclass(frozen=True, slots=True)
class Marker:
    start_s: float
    title: str


@dataclass(frozen=True, slots=True)
class RenderSpec:
    width: int
    height: int
    fps: int
    clips: tuple[Clip, ...]
    voice: tuple[Cue, ...] = ()
    music: Cue | None = None
    captions: tuple[Caption, ...] = ()
    burn_captions: bool = False
    target_lufs: float = -14.0
    true_peak_db: float = -1.5
    max_duration_s: float = 1800.0
    crf: int = 20
    tags: dict[str, str] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)
    chapters: tuple[Marker, ...] = ()

    @property
    def duration_s(self) -> float:
        return round(sum(c.duration_s for c in self.clips), 3)


def safe_name(name: Any) -> str:
    """Return ``name`` if it can be used as a file name in the work dir."""
    text = str(name or "")
    if not SAFE_NAME.match(text) or ".." in text:
        raise SpecError(f"unsafe input name: {text!r}")
    return text


def _num(value: Any, label: str, *, low: float, high: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise SpecError(f"{label} must be a number") from exc
    if number != number or not low <= number <= high:  # NaN or out of range
        raise SpecError(f"{label} must be between {low:g} and {high:g}")
    return number


def parse_spec(raw: dict[str, Any], probes: dict[str, dict[str, Any]] | None = None) -> RenderSpec:
    """Validate a JSON render spec. ``probes`` says which inputs carry audio."""
    probes = probes or {}
    if not isinstance(raw, dict):
        raise SpecError("spec must be an object")
    width = int(_num(raw.get("width"), "width", low=64, high=7680))
    height = int(_num(raw.get("height"), "height", low=64, high=7680))
    if width % 2 or height % 2:
        raise SpecError("width and height must be even")
    fps = int(_num(raw.get("fps", 30), "fps", low=1, high=120))
    raw_clips = raw.get("clips")
    if not isinstance(raw_clips, list) or not raw_clips:
        raise SpecError("spec needs at least one clip")
    if len(raw_clips) > 400:
        raise SpecError("too many clips")
    clips = []
    for index, item in enumerate(raw_clips):
        if not isinstance(item, dict):
            raise SpecError(f"clip {index} must be an object")
        name = safe_name(item.get("name"))
        enter = str(item.get("enter") or "cut")
        if enter not in TRANSITIONS:
            raise SpecError(f"clip {index} enter must be one of {', '.join(TRANSITIONS)}")
        clips.append(
            Clip(
                name=name,
                duration_s=_num(
                    item.get("duration_s"), f"clip {index} duration_s", low=MIN_SLOT_S, high=600
                ),
                in_s=_num(item.get("in_s", 0), f"clip {index} in_s", low=0, high=3600),
                still=bool(item.get("still")),
                has_audio=bool((probes.get(name) or {}).get("has_audio")),
                look_group=str(item.get("look_group") or "")[:200],
                enter=enter if index else "cut",
                enter_s=_num(item.get("enter_s", 0.5), f"clip {index} enter_s", low=0, high=5),
            )
        )
    voice = tuple(
        Cue(
            safe_name(v.get("name")),
            _num(v.get("start_s", 0), "voice start_s", low=0, high=36000),
            _num(v.get("gain_db", 0), "voice gain_db", low=-60, high=20),
        )
        for v in (raw.get("voice") or [])
        if isinstance(v, dict)
    )
    music = None
    if isinstance(raw.get("music"), dict):
        m = raw["music"]
        music = Cue(
            safe_name(m.get("name")),
            0.0,
            _num(m.get("gain_db", -16), "music gain_db", low=-60, high=20),
            parse_quiet(m.get("quiet")),
            _num(m.get("quiet_db", -24), "music quiet_db", low=-60, high=20),
        )
    captions = tuple(
        Caption(
            _num(c.get("start_s"), "caption start_s", low=0, high=36000),
            _num(c.get("end_s"), "caption end_s", low=0, high=36000),
            str(c.get("text") or "")[:500],
        )
        for c in (raw.get("captions") or [])
        if isinstance(c, dict) and str(c.get("text") or "").strip()
    )
    spec = RenderSpec(
        width=width,
        height=height,
        fps=fps,
        clips=_fitting(clips),
        voice=voice,
        music=music,
        captions=captions,
        burn_captions=bool(raw.get("burn_captions")),
        target_lufs=_num(raw.get("target_lufs", -14), "target_lufs", low=-40, high=-5),
        true_peak_db=_num(raw.get("true_peak_db", -1.5), "true_peak_db", low=-9, high=0),
        max_duration_s=_num(raw.get("max_duration_s", 1800), "max_duration_s", low=1, high=14400),
        crf=int(_num(raw.get("crf", 20), "crf", low=12, high=35)),
        tags=parse_tags(raw.get("metadata")),
    )
    if spec.duration_s > spec.max_duration_s:
        raise SpecError(f"the cut is {spec.duration_s:g}s, over the {spec.max_duration_s:g}s limit")
    chapters = parse_chapters(raw.get("chapters"), spec.duration_s)
    return replace(spec, chapters=chapters)


def _fitting(clips: list[Clip]) -> tuple[Clip, ...]:
    """The clips, with no transition longer than half of the clips it joins."""
    fitted = clips[:1]
    for before, clip in pairwise(clips):
        room = min(before.duration_s, clip.duration_s) / 2
        fitted.append(replace(clip, enter_s=round(min(clip.enter_s, room), 3)))
    return tuple(c if c.enter_s >= MIN_TRANSITION_S else replace(c, enter="cut") for c in fitted)


def parse_quiet(raw: Any) -> tuple[tuple[float, float], ...]:
    """When the music plays lower: spans in order that do not touch."""
    if raw is None:
        return ()
    if not isinstance(raw, list) or len(raw) > MAX_QUIET:
        raise SpecError(f"music quiet must be a list of at most {MAX_QUIET}")
    spans: list[tuple[float, float]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise SpecError(f"music quiet {index} must be an object")
        start = _num(item.get("start_s"), f"music quiet {index} start_s", low=0, high=36000)
        end = _num(item.get("end_s"), f"music quiet {index} end_s", low=start, high=36000)
        if spans and start < spans[-1][1] + 2 * RAMP_S:
            raise SpecError("music quiet spans must be in order and apart")
        spans.append((start, end))
    return tuple(spans)


def parse_chapters(raw: Any, duration_s: float) -> tuple[Marker, ...]:
    """Chapter markers: ascending starts inside the cut, one-line titles."""
    if raw is None:
        return ()
    if not isinstance(raw, list) or len(raw) > MAX_CHAPTERS:
        raise SpecError(f"chapters must be a list of at most {MAX_CHAPTERS}")
    markers: list[Marker] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise SpecError(f"chapter {index} must be an object")
        start = _num(
            item.get("start_s"), f"chapter {index} start_s", low=0, high=max(0.0, duration_s)
        )
        if markers and start <= markers[-1].start_s:
            raise SpecError("chapter starts must increase")
        if start >= duration_s:
            raise SpecError(f"chapter {index} starts after the cut ends")
        title = " ".join(
            "".join(ch if ch.isprintable() else " " for ch in str(item.get("title") or "")).split()
        )
        markers.append(Marker(round(start, 3), title[:MAX_CHAPTER_TITLE] or f"Chapter {index + 1}"))
    return tuple(markers)


def parse_tags(raw: Any) -> dict[str, str]:
    """Container metadata tags (provenance, AI label): safe keys, one-line values."""
    if raw is None:
        return {}
    if not isinstance(raw, dict) or len(raw) > MAX_TAGS:
        raise SpecError(f"metadata must be an object with at most {MAX_TAGS} tags")
    tags: dict[str, str] = {}
    for key, value in raw.items():
        if not TAG_KEY.match(str(key)):
            raise SpecError(f"unsafe metadata key: {key!r}")
        text = "".join(ch if ch.isprintable() else " " for ch in str(value or ""))
        tags[str(key)] = text.strip()[:500]
    return tags


def _escape_filter_path(path: str) -> str:
    """Escape a path for use inside a filter argument (subtitles=...)."""
    return path.replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


@dataclass(frozen=True, slots=True)
class Loudness:
    """What the first pass measured, for a loudness change that keeps the mix's dynamics."""

    integrated: float
    true_peak: float
    range: float
    threshold: float
    offset: float


@dataclass(slots=True)
class _Graph:
    """The inputs and filters of one FFmpeg command, while it is put together."""

    inputs_dir: str
    argv: list[str]
    filters: list[str] = field(default_factory=list)
    inputs: int = 0

    def add_input(self, name: str, *, loop_s: float | None = None, repeat: bool = False) -> int:
        if loop_s is not None:
            self.argv.extend(["-loop", "1", "-t", f"{loop_s:.3f}"])
        if repeat:
            # A score shorter than the cut repeats; atrim then cuts it to length.
            self.argv.extend(["-stream_loop", "-1"])
        self.argv.extend(["-protocol_whitelist", "file", "-i", f"{self.inputs_dir}/{name}"])
        self.inputs += 1
        return self.inputs - 1


def is_silent(spec: RenderSpec) -> bool:
    """True when nothing in the cut has sound."""
    return (
        not spec.voice
        and spec.music is None
        and not any(c.has_audio and not c.still for c in spec.clips)
    )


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


def _clip_sound(clip: Clip, src: int, n: int) -> str:
    if clip.has_audio and not clip.still:
        gain = f"volume={clip.gain_db:g}dB," if clip.gain_db else ""
        fade_out = max(0.0, clip.duration_s - CUT_FADE_S)
        return (
            f"[{src}:a]atrim=start={clip.in_s:.3f}:duration={clip.duration_s:.3f},"
            f"asetpts=PTS-STARTPTS,aresample={SAMPLE_RATE},{gain}"
            f"aformat=channel_layouts=stereo,apad=whole_dur={clip.duration_s:.3f},"
            f"afade=t=in:d={CUT_FADE_S:g},afade=t=out:st={fade_out:.3f}:d={CUT_FADE_S:g}[a{n}]"
        )
    return f"anullsrc=r={SAMPLE_RATE}:cl=stereo,atrim=duration={clip.duration_s:.3f}[a{n}]"


def _clip_picture(
    clip: Clip, src: int, n: int, spec: RenderSpec, *, tail: float = 0.0, to_black: float = 0.0
) -> str:
    w, h = spec.width, spec.height
    trim = f"trim=start={clip.in_s:.3f}:duration={clip.duration_s:.3f}," if not clip.still else ""
    seconds = clip.duration_s - tail
    fades = ""
    if clip.enter == "black":
        fades += f",fade=t=in:d={clip.enter_s:.3f}"
    if to_black:
        fades += f",fade=t=out:st={max(0.0, seconds - to_black):.3f}:d={to_black:.3f}"
    if tail:  # what the footage does not have, its last picture fills
        fades += (
            f",tpad=stop_mode=clone:stop_duration={tail:.3f},trim=duration={clip.duration_s:.3f}"
        )
    return (
        f"[{src}:v]{trim}setpts=PTS-STARTPTS,"
        f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
        f"fps={spec.fps},setsar=1,format=yuv420p"
        f"{',' + clip.shift.filter() if clip.shift else ''}{fades}[v{n}]"
    )


def _add_clips(graph: _Graph, spec: RenderSpec, *, picture: bool) -> None:
    """Every clip in order, joined into [acat] and, with the picture, [vcat].

    Clips that follow each other with a cut are one run. A run that fades in starts while
    the one before it runs on, so every clip starts at the same time as without a fade.
    """
    runs: list[list[int]] = []
    for n, planned in enumerate(spec.clips):
        after = spec.clips[n + 1] if n + 1 < len(spec.clips) else None
        tail = after.enter_s if after is not None and after.enter == "fade" else 0.0
        to_black = after.enter_s if after is not None and after.enter == "black" else 0.0
        clip = replace(planned, duration_s=round(planned.duration_s + tail, 3))
        sound = clip.has_audio and not clip.still
        src = -1
        if picture or sound:
            src = graph.add_input(clip.name, loop_s=clip.duration_s if clip.still else None)
        if picture:
            graph.filters.append(_clip_picture(clip, src, n, spec, tail=tail, to_black=to_black))
        graph.filters.append(_clip_sound(clip, src, n))
        if planned.enter == "fade" or not runs:
            runs.append([])
        runs[-1].append(n)
    if len(runs) == 1:
        _join(graph, runs[0], picture, "vcat", "acat")
        return
    for r, run in enumerate(runs):
        _join(graph, run, picture, f"vrun{r}", f"arun{r}")
    _cross_fade(graph, spec, runs, picture)


def _join(graph: _Graph, run: list[int], picture: bool, video: str, audio: str) -> None:
    """One clip after the other."""
    pairs = "".join(f"[v{n}][a{n}]" if picture else f"[a{n}]" for n in run)
    outputs = f"[{video}][{audio}]" if picture else f"[{audio}]"
    graph.filters.append(f"{pairs}concat=n={len(run)}:v={int(picture)}:a=1{outputs}")


def _cross_fade(graph: _Graph, spec: RenderSpec, runs: list[list[int]], picture: bool) -> None:
    """The runs over each other, into [acat] and [vcat]."""
    last = len(runs) - 1
    if picture:  # xfade wants one frame rate and one clock
        graph.filters += [f"[vrun{r}]fps={spec.fps},settb=AVTB[vr{r}]" for r in range(len(runs))]
    video, audio, start = "vr0", "arun0", 0.0
    for r, run in enumerate(runs[1:], start=1):
        start += sum(spec.clips[n].duration_s for n in runs[r - 1])
        seconds = spec.clips[run[0]].enter_s
        if picture:
            joined = "vcat" if r == last else f"vx{r}"
            graph.filters.append(
                f"[{video}][vr{r}]xfade=transition=fade:duration={seconds:.3f}"
                f":offset={start:.3f}[{joined}]"
            )
            video = joined
        joined = "acat" if r == last else f"ax{r}"
        graph.filters.append(
            f"[{audio}][arun{r}]acrossfade=d={seconds:.3f}:c1=tri:c2=tri[{joined}]"
        )
        audio = joined


def _music_volume(cue: Cue) -> str:
    """Its level, and the way down and up again around every quiet span."""
    if not cue.quiet:
        return f"volume={cue.gain_db:g}dB"
    # Each span is 1 inside, 0 outside and a ramp at both ends; spans never overlap.
    inside = "+".join(
        f"clip(min((t-{start - RAMP_S:.3f})/{RAMP_S:g},({end + RAMP_S:.3f}-t)/{RAMP_S:g}),0,1)"
        for start, end in cue.quiet
    )
    drop = cue.quiet_db - cue.gain_db
    return f"volume='pow(10,({cue.gain_db:g}+{drop:g}*({inside}))/20)':eval=frame"


def _add_mix(graph: _Graph, spec: RenderSpec) -> str:
    """Lay voice, effects and music over [acat]; returns the label of the mix."""
    mix = ["[acat]"]
    for n, cue in enumerate(spec.voice):
        src = graph.add_input(cue.name)
        delay = round(cue.start_s * 1000)
        graph.filters.append(
            f"[{src}:a]aresample={SAMPLE_RATE},aformat=channel_layouts=stereo,"
            f"adelay={delay}|{delay},volume={cue.gain_db:g}dB[voice{n}]"
        )
        mix.append(f"[voice{n}]")
    if spec.music is not None:
        src = graph.add_input(spec.music.name, repeat=True)
        fade_at = max(0.0, spec.duration_s - 2.0)
        graph.filters.append(
            f"[{src}:a]aresample={SAMPLE_RATE},aformat=channel_layouts=stereo,"
            f"atrim=duration={spec.duration_s:.3f},{_music_volume(spec.music)},"
            f"afade=t=out:st={fade_at:.3f}:d=2[music]"
        )
        mix.append("[music]")
    if len(mix) == 1:
        return "acat"
    graph.filters.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:normalize=0[amix]")
    return "amix"


def _loudnorm(spec: RenderSpec, measured: Loudness | None = None) -> str:
    """The loudness filter: one gain for the whole film once the mix has been measured."""
    base = f"loudnorm=I={spec.target_lufs:g}:TP={spec.true_peak_db:g}"
    if measured is None:
        return f"{base}:LRA={LOUDNESS_RANGE}"
    # One gain only works when the range asked for is at least the range that is there.
    wanted = min(50.0, max(float(LOUDNESS_RANGE), measured.range))
    return (
        f"{base}:LRA={wanted:g}:measured_I={measured.integrated:g}"
        f":measured_TP={measured.true_peak:g}:measured_LRA={measured.range:g}"
        f":measured_thresh={measured.threshold:g}:offset={measured.offset:g}:linear=true"
    )


def loudness_pass_command(
    spec: RenderSpec, *, inputs_dir: str, ffmpeg: str = "ffmpeg", threads: int = 2
) -> list[str]:
    """The FFmpeg argv that measures the finished mix, without the picture."""
    graph = _Graph(inputs_dir, [ffmpeg, "-nostdin", "-hide_banner", "-nostats"])
    _add_clips(graph, spec, picture=False)
    mix = _add_mix(graph, spec)
    graph.filters.append(f"[{mix}]{_loudnorm(spec)}:print_format=json[aout]")
    return [
        *graph.argv,
        *("-filter_complex", ";".join(graph.filters), "-map", "[aout]"),
        *("-threads", str(max(1, threads)), "-t", f"{spec.duration_s:.3f}", "-f", "null", "-"),
    ]


def build_command(
    spec: RenderSpec,
    *,
    inputs_dir: str,
    output_path: str,
    captions_path: str | None = None,
    chapters_path: str | None = None,
    ffmpeg: str = "ffmpeg",
    max_output_bytes: int = 2_000_000_000,
    threads: int = 2,
    loudness: Loudness | None = None,
) -> list[str]:
    """The FFmpeg argv for ``spec``. Inputs are read only through the file protocol."""
    graph = _Graph(inputs_dir, [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y"])
    _add_clips(graph, spec, picture=True)
    video_label = "vcat"
    if spec.burn_captions and spec.captions and captions_path:
        # libass sizes SRT styles on a 288-line canvas, whatever the frame size.
        # Portrait masters keep captions clear of the platform's bottom UI.
        portrait = spec.height > spec.width
        style = (
            f"FontSize={12 if portrait else 18},Outline=1,Shadow=0,"
            f"MarginV={48 if portrait else 18},Alignment=2,WrapStyle=0"
        )
        graph.filters.append(
            f"[vcat]subtitles='{_escape_filter_path(captions_path)}':force_style='{style}'[vsub]"
        )
        video_label = "vsub"
    audio_label = _add_mix(graph, spec)
    # loudnorm turns pure digital silence into NaN and the AAC encoder fails.
    finish = "anull" if is_silent(spec) else f"{_loudnorm(spec, loudness)},aresample={SAMPLE_RATE}"
    graph.filters.append(f"[{audio_label}]{finish}[aout]")

    argv = graph.argv
    # Input metadata is dropped (clips carry none forward); with chapters the
    # FFMETADATA file is the metadata source, because "-1" also drops the MP4
    # chapter text track that holds the titles.
    source = "-1"
    if spec.chapters and chapters_path:
        argv.extend(["-f", "ffmetadata", "-protocol_whitelist", "file", "-i", chapters_path])
        source = str(graph.inputs)
    argv.extend(["-filter_complex", ";".join(graph.filters)])
    argv.extend(["-map", f"[{video_label}]", "-map", "[aout]", "-map_metadata", source])
    argv.extend(["-map_chapters", source])
    for key, value in spec.tags.items():
        argv.extend(["-metadata", f"{key}={value}"])
    argv.extend(["-c:v", "libx264", "-preset", "veryfast", "-crf", str(spec.crf)])
    argv.extend(["-pix_fmt", "yuv420p", "-r", str(spec.fps)])
    argv.extend(["-c:a", "aac", "-b:a", AUDIO_BITRATE, "-ar", str(SAMPLE_RATE)])
    argv.extend(["-movflags", "+faststart+use_metadata_tags"])
    argv.extend(["-threads", str(max(1, threads)), "-t", f"{spec.duration_s:.3f}"])
    argv.extend(["-fs", str(int(max_output_bytes)), output_path])
    return argv

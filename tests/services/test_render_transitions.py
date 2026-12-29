"""Fades between shots and music that gives way to speech, measured in real renders."""

from __future__ import annotations

import importlib
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

timeline = importlib.import_module("render_worker.timeline")
edit = importlib.import_module("orchestrator.studio.edit")
flow = importlib.import_module("orchestrator.studio.flow")
platform_specs = importlib.import_module("orchestrator.studio.platform_specs")

FPS = 25
RAMP = timeline.RAMP_S


def _run(*args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", *args], capture_output=True)


@pytest.fixture(scope="module")
def inputs(tmp_path_factory) -> Path:
    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg is missing")
    folder = tmp_path_factory.mktemp("in")
    for name, color, tone, seconds in (
        ("red.mp4", "red", 440, 3),
        ("blue.mp4", "blue", 880, 2),
        ("green.mp4", "green", 660, 2),
    ):
        _run(
            *("-f", "lavfi", "-i", f"color=c={color}:s=160x90:r={FPS}"),
            *("-f", "lavfi", "-i", f"sine=frequency={tone}"),
            *("-t", str(seconds), "-pix_fmt", "yuv420p", str(folder / name)),
        ).check_returncode()
    _run("-f", "lavfi", "-i", "sine=frequency=220", "-t", "3", str(folder / "score.wav"))
    return folder


def _plain(color: str) -> str:
    return f"color=c={color}:s=160x90:r={FPS}"


def _render(inputs: Path, out: Path, clips: list[dict[str, Any]], **over: Any) -> Any:
    probes = {name: {"has_audio": True} for name in ("red.mp4", "blue.mp4", "green.mp4")}
    raw = {"width": 160, "height": 90, "fps": FPS, "clips": clips, **over}
    spec = timeline.parse_spec(raw, probes)
    done = _run(*timeline.build_command(spec, inputs_dir=str(inputs), output_path=str(out))[2:])
    assert done.returncode == 0, done.stderr.decode()[-800:]
    measured = _run(
        *timeline.loudness_pass_command(spec, inputs_dir=str(inputs))[1:],
    )
    assert measured.returncode == 0, measured.stderr.decode()[-800:]
    return spec


def _frames(path: Path) -> list[tuple[int, int, int]]:
    """The middle color of every frame."""
    raw = _run(
        *("-i", str(path), "-vf", "crop=2:2,scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-")
    ).stdout
    return [(raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw), 3)]


def test_a_fade_changes_neither_the_length_nor_when_a_shot_starts(inputs, tmp_path) -> None:
    clips = [
        {"name": "red.mp4", "duration_s": 1.5},
        {"name": "blue.mp4", "duration_s": 2, "enter": "fade", "enter_s": 0.6},
        {"name": "green.mp4", "duration_s": 1},
        {"name": "red.mp4", "duration_s": 1, "in_s": 1, "enter": "fade", "enter_s": 0.4},
    ]
    spec = _render(inputs, tmp_path / "fade.mp4", clips)
    assert spec.duration_s == 5.5
    colors = _frames(tmp_path / "fade.mp4")
    assert abs(len(colors) - 5.5 * FPS) <= 1

    def at(seconds: float) -> tuple[int, int, int]:
        return colors[round(seconds * FPS)]

    red, _, blue = at(1.4)
    assert red > 200 and blue < 40  # until its start nothing of the next shot shows
    red, _, blue = at(1.8)
    assert 60 < red < 200 and 60 < blue < 200  # half way through
    # The footage of the blue shot ends with its slot; the picture before it ran on.
    red, _, blue = at(2.2)
    assert red < 40 and blue > 200
    assert at(3.6)[1] > 90 and at(3.6)[2] < 60  # a plain cut
    red, green, _ = at(4.7)
    assert 40 < red < 220 and green > 20
    assert at(5.2)[0] > 200


def test_a_dip_to_black(inputs, tmp_path) -> None:
    clips = [
        {"name": "red.mp4", "duration_s": 1},
        {"name": "blue.mp4", "duration_s": 1, "enter": "black", "enter_s": 0.4},
    ]
    _render(inputs, tmp_path / "black.mp4", clips)
    colors = _frames(tmp_path / "black.mp4")
    assert abs(len(colors) - 2 * FPS) <= 1
    assert max(colors[FPS]) < 40 and colors[10][0] > 200 and colors[40][2] > 200


def test_music_gives_way_to_speech(inputs, tmp_path) -> None:
    clips = [{"name": "score-only.mp4", "duration_s": 6}]
    shutil.copy(inputs / "red.mp4", inputs / "score-only.mp4")
    quiet = [{"start_s": 2, "end_s": 4}]
    music = {"name": "score.wav", "gain_db": -10, "quiet": quiet, "quiet_db": -30}
    _render(inputs, tmp_path / "duck.mp4", clips, music=music)

    def level(start: float) -> float:
        out = _run(
            *("-ss", str(start), "-t", "0.8", "-i", str(tmp_path / "duck.mp4")),
            *("-af", "volumedetect", "-f", "null", "-"),
        ).stderr.decode()
        return float(re.search(r"mean_volume: (-?[\d.]+)", out)[1])

    before, under, after = level(0.5), level(2.6), level(4.2 + RAMP)
    # The render was not measured first, so the loudness filter moves the levels a little.
    assert before - under > 10 and after > under + 10


def test_transitions_that_do_not_fit() -> None:
    def spec(enter_s: float, **over: Any) -> Any:
        clips = [
            {"name": "a.mp4", "duration_s": 1, "enter": "fade"},
            {"name": "b.mp4", "duration_s": 3, "enter": "fade", "enter_s": enter_s},
        ]
        return timeline.parse_spec({"width": 64, "height": 64, "clips": clips, **over})

    first, second = spec(2).clips
    assert first.enter == "cut" and second.enter_s == 0.5
    assert spec(0.01).clips[1].enter == "cut"
    music = {"name": "m.wav", "quiet": [{"start_s": 1, "end_s": 2}, {"start_s": 2.1, "end_s": 3}]}
    with pytest.raises(timeline.SpecError, match="apart"):
        spec(1, music=music)
    with pytest.raises(timeline.SpecError, match="enter must be one of"):
        timeline.parse_spec(
            {"width": 64, "height": 64, "clips": [{"name": "a", "duration_s": 1, "enter": "x"}]}
        )


def _levels(path: Path, step_s: float = 0.02) -> list[float]:
    """The loudest sample of every ``step_s`` of the sound, from 0 to 1."""
    raw = _run("-i", str(path), "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-").stdout
    samples = memoryview(raw[: len(raw) // 2 * 2]).cast("h")
    size = round(8000 * step_s)
    return [
        max(abs(v) for v in samples[i : i + size]) / 32768
        for i in range(0, len(samples) - size, size)
    ]


def test_a_timed_effect_lands_on_its_moment_and_a_background_ends_with_its_shot(
    inputs, tmp_path
) -> None:
    # As a sound model may send it: most of a second of silence, then the hit.
    _run(
        *("-f", "lavfi", "-i", "sine=frequency=1000:duration=0.3"),
        *("-af", "adelay=800,volume=12dB", str(inputs / "hit.wav")),
    ).check_returncode()
    _run(
        *("-f", "lavfi", "-i", "sine=frequency=300:duration=3", str(inputs / "wind.wav")),
    ).check_returncode()
    _run(
        *("-f", "lavfi", "-i", f"color=c=red:s=160x90:r={FPS}", "-t", "4"),
        *("-pix_fmt", "yuv420p", str(inputs / "mute.mp4")),
    ).check_returncode()
    clips = [{"name": "mute.mp4", "duration_s": 4}]
    out = tmp_path / "hit.mp4"
    _render(inputs, out, clips, voice=[{"name": "hit.wav", "start_s": 2.4, "skip_silence": True}])
    heard = [n * 0.02 for n, level in enumerate(_levels(out)) if level > 0.1]
    assert heard[0] == pytest.approx(2.4, abs=0.05) and heard[-1] < 2.8

    _render(inputs, out, clips, voice=[{"name": "wind.wav", "start_s": 0.5, "length_s": 1.5}])
    heard = [n * 0.02 for n, level in enumerate(_levels(out)) if level > 0.05]
    assert heard[0] == pytest.approx(0.5, abs=0.05) and 1.7 < heard[-1] <= 2.03


def test_a_sound_stays_with_its_picture_when_the_flow_master_trims_the_cut(
    inputs, tmp_path
) -> None:
    """The ball is caught 2 s into its clip: the picture turns green and the hit is heard."""
    _run(
        *("-f", "lavfi", "-i", "sine=frequency=1000:duration=0.3"),
        *("-af", "adelay=800,volume=12dB", str(inputs / "smack.wav")),
    ).check_returncode()
    for name, colors in (("throw", ("blue", "blue")), ("catch", ("red", "green"))):
        _run(
            *(part for c in colors for part in ("-f", "lavfi", "-t", "2", "-i", _plain(c))),
            *("-filter_complex", "concat=n=2", "-pix_fmt", "yuv420p", str(inputs / f"{name}.mp4")),
        ).check_returncode()
    looked = {"before_asset": "throw", "after_asset": "catch"}
    meta = {"cue": "moment", "at_s": 2.0, "clip_asset_id": "catch"}
    smack = {"asset_id": "smack", "uri": "x/smack.wav", "shot_id": "s2", "kind": "sfx"}
    whole = edit.Cut(
        items=[
            edit.CutItem("s1", "throw", "x/throw.mp4", 4.0),
            edit.CutItem("s2", "catch", "x/catch.mp4", 4.0),
        ]
    )
    for trims, caught_at in (
        ({}, 6.0),
        ({"end_earlier_s": 0.6, "start_later_s": 0.9}, 4.5),
        ({"start_later_s": 1.5, "join": "fade"}, 4.5),
    ):
        cut = flow.smooth(whole, {"cuts": [{**looked, **trims}]}, [])
        youtube = platform_specs.get_platform_spec("youtube")
        made = edit.render_spec(cut, youtube, cues=[], voice=[{**smack, "metadata": meta}])
        out = tmp_path / "caught.mp4"
        _render(inputs, out, made["clips"], voice=made["voice"])
        green = [n / FPS for n, (r, g, b) in enumerate(_frames(out)) if g > 80 and r < 80 > b]
        heard = [n * 0.02 for n, level in enumerate(_levels(out)) if level > 0.1]
        assert green[0] == pytest.approx(caught_at, abs=0.05)
        assert heard[0] == pytest.approx(green[0], abs=0.07)


def test_an_effect_that_is_all_silence_does_not_break_the_render(inputs, tmp_path) -> None:
    _run(
        *("-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "1", str(inputs / "none.wav")),
    ).check_returncode()
    clips = [{"name": "red.mp4", "duration_s": 2}]
    voice = [{"name": "none.wav", "start_s": 1, "skip_silence": True}]
    spec = _render(inputs, tmp_path / "none.mp4", clips, voice=voice)
    assert spec.duration_s == 2 and len(_levels(tmp_path / "none.mp4")) >= 95

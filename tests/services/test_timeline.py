"""The timeline a person edits, and the project for other editing programs."""

from __future__ import annotations

import importlib
import io
import zipfile
from typing import Any
from xml.etree import ElementTree as ET

import pytest
from test_idea_to_master import Studio, _probe, studio  # noqa: F401
from test_studio_productions import client, db, pg_dsn  # noqa: F401
from test_studio_render import storage  # noqa: F401

# Whole films with a real FFmpeg: the draft that is watched, and the film.
pytestmark = pytest.mark.timeout(300)

edit = importlib.import_module("orchestrator.studio.edit")
rules = importlib.import_module("orchestrator.studio.timeline")
xml = importlib.import_module("orchestrator.studio.editor_xml")
object_store = importlib.import_module("orchestrator.object_store")
export = importlib.import_module("orchestrator.studio_editor_export")
ProductionError = importlib.import_module("orchestrator.studio.production_records").ProductionError

SAVED = "2026-12-28T10:00:00+00:00"
BEFORE, AFTER = "2026-12-28T09:00:00+00:00", "2026-12-28T11:00:00+00:00"


def _clip(shot: str, name: str = "", at: str = BEFORE, seconds: float = 6) -> dict[str, Any]:
    ident = name or f"{shot}-1"
    return {
        "asset_id": ident,
        "shot_id": shot,
        "kind": "video",
        "role": "clip",
        "uri": f"s3://b/{ident}.mp4",
        "duration_s": seconds,
        "created_at": at,
    }


def _plan(*chapters: tuple[str, list[str]]) -> list[dict[str, Any]]:
    return [
        {
            "id": f"sc{n}",
            "chapter": chapter,
            "act": "",
            "shots": [{"id": s, "duration_s": 5, "description": s, "metadata": {}} for s in shots],
        }
        for n, (chapter, shots) in enumerate(chapters)
    ]


PLAN = _plan(("", ["a", "b", "c"]))
CLIPS = [_clip("a"), _clip("a", "a-0", "2026-12-28T08:00:00+00:00"), _clip("b"), _clip("c")]


def _row(shot: str, **over: Any) -> dict[str, Any]:
    return {"shot_id": shot, "in_s": 0, "duration_s": 5, "enter": "cut", **over}


def _applied(items: list[dict[str, Any]], plan: Any = None, clips: Any = None) -> Any:
    plan, clips = plan or PLAN, clips or CLIPS
    saved = {"at": SAVED, "items": items}
    return rules.apply(edit.build_cut(plan, clips), saved, plan, clips)


def test_order_trims_takes_and_transitions() -> None:
    cut = _applied(
        [
            _row("c", enter="fade", enter_s=1),
            _row("a", asset_id="a-0", in_s=1.5, duration_s=9),
            _row("b"),
        ]
    )
    assert [i.shot_id for i in cut.items] == ["c", "a", "b"]
    first, second, _ = cut.items
    assert (first.enter, first.enter_s) == ("fade", 1)
    # Never more than there is of the clip.
    assert (second.asset_id, second.in_s, second.duration_s) == ("a-0", 1.5, 4.5)
    platform = edit.masters_for(["youtube"])[0]
    clips = edit.render_spec(cut, platform, cues=[])["clips"]
    assert clips[0]["enter"] == "fade" and clips[1]["in_s"] == 1.5 and "enter" not in clips[2]


def test_what_was_filmed_or_changed_since_plays_as_the_studio_cut_it() -> None:
    trimmed = [_row("b", duration_s=2), _row("a", duration_s=2), _row("c", duration_s=2)]
    plan = _plan(("", ["a", "b", "new", "c"]))
    plan[0]["shots"][3]["metadata"] = {"revisions": [{"at": AFTER}]}
    clips = [_clip("a"), _clip("b"), _clip("b", "b-2", AFTER), _clip("new"), _clip("c")]
    cut = _applied(trimmed, plan, clips)
    # The new shot follows the one before it in the script, wherever that is now.
    assert [i.shot_id for i in cut.items] == ["b", "new", "a", "c"]
    lengths = {i.shot_id: i.duration_s for i in cut.items}
    assert lengths == {"b": 5, "new": 5, "a": 2, "c": 5}
    assert cut.items[0].asset_id == "b-2"


@pytest.mark.parametrize(
    ("items", "words"),
    [
        ([_row("a"), _row("b")], "has changed since"),
        ([_row("a"), _row("b"), _row("c", in_s=3)], "shot 3 has 6 seconds"),
        ([_row("a"), _row("b"), _row("c", duration_s=0.2)], "0.5 seconds or more"),
        ([_row("a", asset_id="b-1"), _row("b"), _row("c")], "take is not there"),
    ],
)
def test_a_timeline_that_cannot_be_cut_is_refused(items, words) -> None:
    with pytest.raises(ProductionError, match=words):
        rules.check(items, edit.build_cut(PLAN, CLIPS), PLAN, CLIPS)


def test_a_shot_stays_in_its_chapter() -> None:
    plan = _plan(("One", ["a", "b"]), ("Two", ["c"]))
    cut = edit.build_cut(plan, CLIPS)
    assert rules.check([_row("b"), _row("a"), _row("c")], cut, plan, CLIPS)
    with pytest.raises(ProductionError, match="inside its act and chapter"):
        rules.check([_row("a"), _row("c"), _row("b")], cut, plan, CLIPS)


def test_music_is_lower_while_somebody_speaks() -> None:
    plan = _plan(("", ["a", "b", "c"]))
    plan[0]["shots"][0]["dialogue"] = "Hello"
    cut = edit.build_cut(plan, CLIPS)
    voice = [
        {"kind": "voice", "role": "narration", "shot_id": "c", "asset_id": "v", "uri": "s3://v.wav"}
        | {"duration_s": 2}
    ]
    music = {"asset_id": "m", "uri": "s3://m.mp3"}
    platform = edit.masters_for(["youtube"])[0]

    def score(**over: Any) -> dict[str, Any]:
        return edit.render_spec(cut, platform, cues=[], music=music, voice=voice, **over)["music"]

    assert score() == {
        "name": "m.mp3",
        "gain_db": -16,
        "quiet": [{"start_s": 0, "end_s": 5}, {"start_s": 10, "end_s": 12}],
        "quiet_db": -24,
    }
    assert score(duck=False, music_level_db=2) == {"name": "m.mp3", "gain_db": -20}
    assert rules.warnings(cut, [{**voice[0], "duration_s": 6}]) == [
        "The line spoken over shot 3 runs 1.0 s past the end of the film."
    ]


def test_a_person_cuts_the_film_again_and_takes_it_to_another_program(
    studio,
    tmp_path,
    monkeypatch,
) -> None:
    def open_object(_s, key, byte_range=None, **_):
        body = studio.files.get(key)
        return body and object_store.OpenObject(iter([body]), len(body), None)

    monkeypatch.setattr(object_store, "open_object", open_object)
    monkeypatch.setattr(object_store, "object_storage_ready", lambda _s: True)
    studio.write()
    assert "first time" in studio.api.get(f"/internal/productions/{studio.pid}/timeline").text
    assert studio.film()["status"] == "in_review"
    shown = studio.get("timeline")
    assert shown["editable"] and not shown["changed"] and shown["music"]["there"]
    assert [len(row["takes"]) for row in shown["items"]] == [1, 1, 1]
    keep = ("shot_id", "asset_id", "in_s", "duration_s", "enter", "enter_s")
    rows = [{k: row[k] for k in keep} for row in shown["items"]]

    rows = [rows[1], rows[0], rows[2]]
    rows[0]["duration_s"] = 3
    rows[1] |= {"enter": "fade", "in_s": 1, "duration_s": 3}
    rows[2]["enter"] = "black"
    done = studio.post("timeline", 202, items=rows, music={"level_db": -3}, wait=True)
    assert done["status"] == "in_review" and done["duration_s"] == 11
    master = studio.get("masters")["masters"][0]
    assert master["metadata"]["shots"] == [row["shot_id"] for row in rows]
    path = tmp_path / "again.mp4"
    path.write_bytes(studio.files[master["uri"].split("/", 3)[3]])
    assert float(_probe(path)["format"]["duration"]) == pytest.approx(11, abs=0.2)
    shown = studio.get("timeline")
    assert shown["changed"] and shown["music"]["level_db"] == -3
    assert studio.get()["cost_actual_usd"] == 0

    answer = studio.api.get(f"/internal/productions/{studio.pid}/export/editors")
    assert answer.status_code == 200, answer.text
    archive = zipfile.ZipFile(io.BytesIO(answer.content))
    names = {n.split("/", 1)[1] for n in archive.namelist()}
    root = ET.fromstring(archive.read("The Kite for editors/Timeline.xml"))
    linked = {node.text.replace("%20", " ") for node in root.iter("pathurl")}
    assert linked and linked <= names and {"Captions.srt", "Read me.txt"} <= names
    video, *_ = root.findall("sequence/media/video/track")
    clips = video.findall("clipitem")
    assert [c.findtext("start") for c in clips] == ["0", "-1", "180"]
    assert [c.findtext("out") for c in clips] == ["105", "120", "150"]
    [fade] = video.findall("transitionitem")
    assert (fade.findtext("start"), fade.findtext("end")) == ("90", "105")
    assert "Shot 3 comes in through black" in archive.read(
        "The Kite for editors/Read me.txt"
    ).decode().replace("\r\n", "\n")

    # Without any shots the studio's own cut comes back.
    assert studio.post("timeline", 202, items=[], wait=True)["duration_s"] == 15
    refused = studio.post("timeline", 409, items=rows[:2], wait=True)
    assert "changed since" in refused["detail"]
    assert studio.get("timeline")["changed"] is False


def test_lines_that_overlap_get_their_own_track() -> None:
    def line(start: float, seconds: float) -> Any:
        return xml.Placed(xml.Source(f"{start}.wav", seconds), start, seconds)

    tracks = export._apart([line(4, 2), line(0, 5), line(5, 1)])
    assert [[p.start_s for p in track] for track in tracks] == [[0, 5], [4]]


def test_the_score_repeats_and_keeps_its_level() -> None:
    music = {"gain_db": -16, "quiet_db": -24, "quiet": [{"start_s": 9, "end_s": 12}]}
    first, second = export._score("m.mp3", 10, 15, music)
    assert (first.duration_s, second.start_s, second.duration_s) == (10, 10, 5)
    assert first.levels == ((0.0, -16), (8.6, -16), (9, -24))
    assert second.levels[0] == (0.0, -24) and second.levels[-1][1] == -16


def test_the_size_of_a_clip() -> None:
    def size(**made: Any) -> tuple[int, int]:
        return export._size({"metadata": {"provider_metadata": made}})

    assert size(aspect_ratio="16:9", resolution="720p") == (1280, 720)
    assert size(aspect_ratio="9:16", resolution="1080p") == (1080, 1920)
    assert size(aspect_ratio="wide") == (0, 0)
    assert export._size({"width": 10, "height": 20}) == (10, 20)

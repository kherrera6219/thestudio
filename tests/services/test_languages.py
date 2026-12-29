"""A finished film in other languages: subtitles and a dubbed narrator."""

from __future__ import annotations

import importlib
import re
from pathlib import Path

import pytest
from test_idea_to_master import studio  # noqa: F401
from test_studio_productions import client, db, pg_dsn  # noqa: F401
from test_studio_render import storage  # noqa: F401

# Whole films with a real FFmpeg: the draft that is watched, and the film.
pytestmark = pytest.mark.timeout(300)

edit = importlib.import_module("orchestrator.studio.edit")
rules = importlib.import_module("orchestrator.studio.translate")
studio_viewing = importlib.import_module("orchestrator.studio_viewing")
studio_translate = importlib.import_module("orchestrator.studio_translate")
studio_render = importlib.import_module("orchestrator.studio_render")

ROOT = Path(__file__).resolve().parents[2]


def _cut(*lines: str):
    return edit.Cut(
        [edit.CutItem(f"s{n}", f"a{n}", "s3://x", 3.0, dialogue=t) for n, t in enumerate(lines)]
    )


def test_the_console_offers_the_same_languages() -> None:
    listed = (ROOT / "apps/mission-control/app/lib/languages.ts").read_text(encoding="utf-8")
    assert dict(re.findall(r'\["(\w\w)", "(\w+)"\]', listed)) == {
        code: one.name for code, one in rules.LANGUAGES.items()
    }
    with pytest.raises(LookupError):
        rules.language("xx")


def test_a_translation_is_whole_or_it_is_none() -> None:
    lines = rules.spoken_lines(_cut("Hello  there.", "", "Bye."), ["s2"])
    assert [(x["id"], x["text"], x["narrator"]) for x in lines] == [
        ("s0", "Hello there.", False),
        ("s2", "Bye.", True),
    ]
    whole = {"lines": [{"id": "s0", "text": "Hola."}, {"id": "s2", "text": " Adiós. "}]}
    assert rules.parse(whole, lines) == {"s0": "Hola.", "s2": "Adiós."}
    for broken in (None, {}, {"lines": "no"}, {"lines": whole["lines"][:1]}):
        assert rules.parse(broken, lines) is None
    prompt = rules.build_prompt(lines, rules.language("es"), "Film")
    assert "into Spanish" in prompt and '"narrator": true' in prompt


def test_only_lines_that_changed_are_translated_again() -> None:
    lines = rules.spoken_lines(_cut("Hello.", "Bye."), [])
    saved = {"s0": {"source": "Hello.", "text": "Hola."}, "s1": {"source": "Old", "text": "x"}}
    assert rules.still_good(lines, saved) == {"s0": "Hola."}
    assert rules.still_good(lines, None) == {}


def test_subtitles_fit_the_script_of_the_language() -> None:
    japanese = rules.language("ja")
    cues = edit.caption_cues(_cut("灯台は島の上に立っています。" * 4), japanese.style)
    rows = [row for cue in cues for row in cue["text"].split("\n")]
    assert max(map(len, rows)) <= 16 and not japanese.drawable
    # The line as it is read, not as it was filmed.
    assert rules.in_language(_cut("Hello."), {"s0": "Hola."}).items[0].dialogue == "Hola."


def _film(studio) -> None:
    studio.write()
    studio.film()


def test_subtitles_are_made_and_kept(studio) -> None:
    studio.write()
    studio.post("language", 409, language="es")  # not cut yet
    studio.film()
    studio.post("language", 404, language="xx")
    made = studio.post("language", language="es")["made"]
    assert made["name"] == "Spanish" and made["masters"] == [] and made["lines"]
    captions = studio.get("assets?kind=caption")["assets"]
    [subtitles] = [a for a in captions if a["asset_id"] == made["subtitles_asset_id"]]
    assert subtitles["role"] == "subtitles-es"
    assert studio.get("")["metadata"]["languages"]["es"]["lines"] == made["lines"]


def test_a_narrator_is_dubbed_in_a_master_of_its_own(studio) -> None:
    _film(studio)
    before = studio.get("masters")["masters"]
    made = studio.post("language", language="de", dub=True)["made"]
    assert made["problems"] == [] and made["in_the_clips"] == 2
    assert [m["role"] for m in made["masters"]] == [f"{m['role']}-de" for m in before]
    masters = studio.get("masters")["masters"]
    dubbed = [m for m in masters if m["metadata"].get("language") == "de"]
    assert len(dubbed) == len(before) and len(masters) == 2 * len(before)
    lines = [a for a in studio.get("assets?kind=voice")["assets"] if a["role"] == "dub"]
    assert len(lines) == 1 and len(made["lines"]) == 3
    # The film itself keeps its first narrator.
    cut = edit.Cut([edit.CutItem(lines[0]["shot_id"], "a", "s3://x", 3.0)])
    beds = studio_render._audio_beds(studio.get("assets")["assets"], cut)[1]
    assert {a["role"] for a in beds if a["kind"] == "voice"} == {"narration"}
    assert studio_viewing._newest_first(masters)[studio_viewing.FILM]["asset_id"] in {
        m["asset_id"] for m in before
    }
    # A new cut is told apart from the one before it, and from its dubbed version.
    assert {m["metadata"]["revision"] for m in masters} == {1}
    # The second time every line is there already.
    studio.post("language", language="de", dub=True)
    again = [a for a in studio.get("assets?kind=voice")["assets"] if a["role"] == "dub"]
    assert len(again) == len(lines)


def test_characters_are_not_dubbed(studio, monkeypatch) -> None:
    _film(studio)
    monkeypatch.setattr(studio_translate, "_narrated", lambda _film: [])
    refused = studio.post("language", 409, language="fr", dub=True)
    assert "no narrator" in refused["detail"]

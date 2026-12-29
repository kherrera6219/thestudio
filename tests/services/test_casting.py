"""What a film is made to look like: own pictures, ready-made looks and the cast of other films."""

from __future__ import annotations

import base64
import importlib

import pytest
from test_idea_to_master import IDEA, Studio, studio  # noqa: F401
from test_studio_productions import client, db, pg_dsn  # noqa: F401
from test_studio_render import storage  # noqa: F401

# Whole films with a real FFmpeg: the draft that is watched, and the film.
pytestmark = pytest.mark.timeout(300)

own = importlib.import_module("orchestrator.studio.own_pictures")
sample = importlib.import_module("orchestrator.studio.sample_script")
shoot = importlib.import_module("orchestrator.studio.shoot")
looks = importlib.import_module("orchestrator.studio.looks")
direction = importlib.import_module("orchestrator.studio.direction")

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 40


def _picture(studio, code: int = 200, data: bytes = PNG, **body):
    asked = {"kind": "character", "name": "Pip", "rights_confirmed": True, **body}
    encoded = base64.b64encode(data).decode()
    return studio.post("own-picture", code, picture_base64=encoded, **asked)


def _write(studio: Studio) -> None:
    """This film from its idea to its script, without starting another one."""
    studio.post("producer", message=IDEA)
    assert studio.post("rights-review")["clear"]
    studio.post("lock-brief", cost_cap_usd=0)
    studio.post("script")


def _references(studio):
    images = studio.get("assets?kind=image")["assets"]
    return [a for a in images if a["role"].endswith("_ref")]


def test_only_pictures_get_through_and_legal_must_answer() -> None:
    picture = own.OwnPicture("character", "Pip", PNG)
    assert own.check(picture) == "image/png"
    for bad, words in [
        (own.OwnPicture("character", "Pip", b"<svg/>"), "PNG, JPEG or WebP"),
        (own.OwnPicture("character", " ", PNG), "who or what"),
        (own.OwnPicture("character", "Pip", PNG + b"x" * own.MAX_BYTES), "larger than 4 MB"),
    ]:
        with pytest.raises(own.PictureRefused, match=words):
            own.check(bad)
    for unusable in (None, {}, {"flags": "none"}, []):
        with pytest.raises(own.PictureUnchecked):
            own.parse_review(unusable)
    assert own.parse_review({"flags": [{"name": "A star", "reason": "real"}, {}]})[0] == [
        "A star: real",
        "something the studio can't use",
    ]


def test_a_product_is_followed_where_a_shot_names_it() -> None:
    lamp = {"asset_id": "lamp"}
    references = {"product:glow-lamp": lamp, "location:pier": {"asset_id": "pier"}}
    shot = {"description": "A hand lifts the Glow Lamp.", "location": "pier"}
    assert [a["asset_id"] for a in shoot.shot_references(shot, references)] == ["lamp", "pier"]
    other = {"description": "The glow lamps go out."}
    assert shoot.shot_references(other, references) == []


def test_the_picked_look_goes_ahead_of_the_designers_words() -> None:
    production = {
        "title": "T",
        "brief": {"logline": "x"},
        "metadata": {
            "own_look": {"look": "clay models"},
            "direction": {"style_guide": {"palette": "blue"}},
        },
    }
    look = direction.directed_brief(production).look
    assert look.index("clay models") < look.index("palette: blue")
    assert len({one["id"] for one in (*looks.LOOKS, *looks.CAMERA)}) == len(looks.LOOKS) + len(
        looks.CAMERA
    )


def test_own_pictures_are_checked_kept_and_followed(studio, monkeypatch) -> None:
    studio.create()
    studio.post("own-picture", 400, kind="character", name="Pip", picture_base64="AAAA")
    assert "PNG" in _picture(studio, 409, data=b"GIF89a")["detail"]

    # Legal says no, or nobody could look: nothing is stored either way.
    real = sample.SCRIPTS["studio own picture review"]
    said = {"flags": [{"name": "Famous Robot", "reason": "a known film character"}]}
    monkeypatch.setitem(sample.SCRIPTS, "studio own picture review", (real[0], lambda _p: said))
    assert "Famous Robot" in _picture(studio, 409)["detail"]
    monkeypatch.setitem(sample.SCRIPTS, "studio own picture review", (real[0], lambda _p: {}))
    assert "no model could look" in _picture(studio, 503)["detail"]
    assert _references(studio) == []

    monkeypatch.setitem(sample.SCRIPTS, "studio own picture review", real)
    first = _picture(studio)["asset"]
    second = _picture(studio, data=PNG + b"2")["asset"]
    assert second["metadata"]["subject"] == "character:pip"
    assert second["provider"] == "own-picture" and not second["cost_usd"]
    verdicts = {a["asset_id"]: a["metadata"]["art_review"]["verdict"] for a in _references(studio)}
    assert verdicts == {first["asset_id"]: "replaced", second["asset_id"]: "pass"}

    _picture(studio, kind="style", name="", data=PNG + b"3")
    assert studio.get()["metadata"]["own_look"]["look"] == "flat shapes and soft blue light"

    # The film is made with it: no other picture of Pip is drawn.
    _write(studio)
    studio.film()
    pips = [a for a in _references(studio) if a["metadata"]["subject"] == "character:pip"]
    assert len(pips) == 2
    takes = [
        take for sid in studio.shot_ids() for take in studio.get(f"shots/{sid}/takes")["takes"]
    ]
    assert takes and all(second["asset_id"] in take["metadata"]["references"] for take in takes)


def test_a_ready_made_look_replaces_the_sample(studio) -> None:
    studio.create()
    _picture(studio, kind="style")
    studio.post("look", 404, look_id="nothing")
    assert studio.post("look", look_id="clay")["look"]["preset"] == "clay"
    assert _references(studio)[0]["metadata"]["art_review"]["verdict"] == "replaced"
    assert studio.post("look", look_id="")["look"] is None
    assert studio.get()["metadata"]["own_look"] is None


def test_a_character_comes_from_an_earlier_film(studio) -> None:
    studio.create("First")
    _write(studio)
    studio.film()
    pip = next(a for a in _references(studio) if a["metadata"]["subject"] == "character:pip")
    first = studio.pid

    studio.create("Second")
    studio.post("cast", 404, asset_id="asset-nobody")
    given = studio.post("cast", asset_id=pip["asset_id"], name="Pip")["asset"]
    assert given["uri"] == pip["uri"] and not given["cost_usd"]
    assert given["metadata"]["reused_from"]["production_id"] == first
    brief = studio.get()["brief"]
    assert brief["characters"] == [
        {"name": "Pip", "description": "a small round robot", "voice": "bright and slow"}
    ]
    # Once more changes nothing but which copy is followed.
    studio.post("cast", asset_id=pip["asset_id"], name="pip")
    assert len(studio.get()["brief"]["characters"]) == 1
    assert studio.post("series", series="  Harbor   tales ")["series"] == "Harbor tales"
    assert studio.get()["brief"]["series"] == "Harbor tales"
    assert len(studio.get()["brief"]["characters"]) == 1

    _write(studio)
    studio.post("series", 409, series="Late")
    assert (
        "no character called Zed"
        in studio.post("cast", 409, asset_id=pip["asset_id"], name="Zed")["detail"]
    )

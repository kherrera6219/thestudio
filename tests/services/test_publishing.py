"""Titles, descriptions and hashtags for a finished film."""

from __future__ import annotations

import importlib

import pytest
from test_idea_to_master import studio  # noqa: F401
from test_studio_productions import client, db, pg_dsn  # noqa: F401
from test_studio_render import storage  # noqa: F401

# Whole films with a real FFmpeg: the draft that is watched, and the film.
pytestmark = pytest.mark.timeout(300)

rules = importlib.import_module("orchestrator.studio.publishing")
brief_rules = importlib.import_module("orchestrator.studio.brief")
studio_publishing = importlib.import_module("orchestrator.studio_publishing")
studio_direction = importlib.import_module("orchestrator.studio_direction")

GOOD = {
    "audience": "People who like small stories.",
    "titles": [{"title": "The Kite", "why": "Short."}],
    "posts": [{"platform": "tiktok", "description": "A kite.", "hashtags": ["#kite"]}],
}


def test_a_film_can_go_wherever_its_shape_fits() -> None:
    vertical = ["youtube_shorts", "tiktok", "instagram_reels", "facebook_reels"]
    assert rules.platforms_for(["tiktok"]) == ["tiktok", "youtube_shorts", *vertical[2:]]
    assert rules.platforms_for(["film_master"]) == ["youtube", "facebook"]
    assert set(rules.POST_LIMITS) == set(rules.PLATFORM_SPECS) - {"film_master"}


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("#Short Film", "#ShortFilm"),
        ("ai-film!", "#aifilm"),
        ("#हिन्दी", "#हिन्दी"),
        ("#2026", ""),
        ("##", ""),
        (None, ""),
        ("x" * 60, ""),
    ],
)
def test_a_hashtag_is_one_that_platforms_take(given, kept) -> None:
    assert rules.hashtag(given) == kept


def test_suggestions_stay_within_what_a_platform_takes() -> None:
    raw = {
        "titles": ["Plain", {"title": "plain"}, {"title": "x" * 101}, {"title": " ", "why": "?"}],
        "posts": [
            {
                "platform": "tiktok",
                "description": "word " * 900 + "\n\n#one #two",
                "hashtags": ["#a", "#A", "#b", "#c", "#d", "#e", "#f"],
            },
            {"platform": "myspace", "description": "No."},
            {"platform": "youtube", "description": ["not text"]},
        ],
        "__grounding_sources__": [{"title": "Page", "uri": "https://example.com"}],
    }
    found = rules.parse(raw, ["tiktok", "youtube"])
    assert found["titles"] == [{"title": "Plain", "why": ""}]
    [post] = found["posts"]
    assert post["hashtags"] == ["#a", "#b", "#c", "#d", "#e"]
    assert post["description"].endswith("word…") and "#" not in post["description"]
    whole = f"{post['description']}\n\n{' '.join(post['hashtags'])}"
    assert 2150 < len(whole) <= rules.POST_LIMITS["tiktok"].text
    assert found["sources"] == [{"title": "Page", "uri": "https://example.com"}]


@pytest.mark.parametrize("raw", [None, [], {}, {**GOOD, "titles": []}, {**GOOD, "posts": "no"}])
def test_an_answer_without_a_title_or_a_post_is_none(raw) -> None:
    assert rules.parse(raw, ["tiktok"]) is None


def test_a_wish_asks_for_other_titles() -> None:
    brief, _ = brief_rules.normalize_brief({"title": "T", "logline": "L", "platforms": ["tiktok"]})
    ask = {"today": "2026-12-28", "before": ["Old title"]}
    plain = rules.build_prompt(brief, [], ["tiktok"], **ask)
    assert "Old title" not in plain and "at most 5 hashtags" in plain and "2026-12-28" in plain
    wished = rules.build_prompt(brief, [], ["tiktok"], wish="funnier", **ask)
    assert "Old title" in wished and "THE CLIENT'S WISH: funnier" in wished


def test_a_finished_film_gets_its_words_and_they_are_kept(studio) -> None:
    studio.write()
    assert "finished" in studio.post("publishing", 409)["detail"]
    studio.film()
    made = studio.post("publishing")["publishing"]
    assert made["titles"][0]["title"] == "A Film of Test Patterns"
    assert made["posts"] and made["legal"] == {"read": True, "found": []}
    assert studio.get("")["metadata"]["publishing"] == made
    assert studio.get("")["status"] == "in_review"


def test_what_legal_finds_is_shown_and_a_bad_answer_changes_nothing(studio, monkeypatch) -> None:
    studio.write()
    studio.film()
    answer = {**GOOD, "titles": ["Famous Person Flies a Kite"]}
    answer["posts"] = [{**GOOD["posts"][0], "platform": key} for key in rules.POST_LIMITS]

    async def model(*_args):
        return answer, "gemini/test"

    monkeypatch.setattr(studio_direction, "searching_call", model)
    made = studio.post("publishing", wish="  about   people ")["publishing"]
    assert made["wish"] == "about people" and made["model"] == "gemini/test"
    assert [one["name"] for one in made["legal"]["found"]] == ["Famous Person"]
    answer = None
    assert "try it again" in studio.post("publishing", 409)["detail"]
    assert studio.get("")["metadata"]["publishing"] == made

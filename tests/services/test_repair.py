"""Changing one thing in a filmed clip."""

from __future__ import annotations

import importlib
import json

import httpx
import pytest
from test_idea_to_master import studio  # noqa: F401
from test_studio_generation import FILE_URI, _provider, _run, _video_handler
from test_studio_productions import client, db, pg_dsn  # noqa: F401
from test_studio_render import storage  # noqa: F401

# Whole films with a real FFmpeg: the draft that is watched, and the film.
pytestmark = pytest.mark.timeout(300)

media = importlib.import_module("orchestrator.studio.media_providers")
timeline = importlib.import_module("orchestrator.studio.timeline")
cost = importlib.import_module("orchestrator.studio.cost")
repair = importlib.import_module("orchestrator.studio_repair")

UPLOAD = "https://generativelanguage.googleapis.com/upload/session-1"


def _google(calls: list, *, target: str = UPLOAD, state: str = "ACTIVE"):
    """Google's file store in front of the video model of the other tests."""
    video = _video_handler([])

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        path = request.url.path
        if path.endswith("/upload/v1beta/files"):
            return httpx.Response(200, headers={"x-goog-upload-url": target})
        if path.endswith("/upload/session-1"):
            return httpx.Response(200, json={"file": {"name": "files/mine"}})
        if path.endswith("/files/mine"):
            return httpx.Response(200, json={"state": state})
        return video(request)

    return handler


def test_the_clip_goes_to_google_is_changed_and_removed_there() -> None:
    calls: list[httpx.Request] = []
    provider = _provider(media.MediaKind.VIDEO, _google(calls))
    result = _run(
        provider, prompt="Make the lamp blue.", duration_s=6, options={media.EDIT_VIDEO: b"clip"}
    )
    assert result.content and result.metadata["edited"] is True and result.duration_s == 6
    sent = next(c for c in calls if c.url.path.endswith("/session-1"))
    assert sent.content == b"clip" and "x-goog-api-key" not in sent.headers
    order = json.loads(next(c for c in calls if c.url.path.endswith("/interactions")).content)
    assert order["input"][0]["uri"].endswith("/v1beta/files/mine")
    assert order["generation_config"] == {"video_config": {"task": "edit"}}
    # The length and the shape are the clip's own.
    assert not {"duration", "aspect_ratio"} & set(order["response_format"])
    assert [c.url.path for c in calls if c.method == "DELETE" and "/files/" in c.url.path] == [
        "/v1beta/files/mine"
    ]
    assert FILE_URI


@pytest.mark.parametrize(
    "broken", [{"target": "https://elsewhere.example/x"}, {"target": ""}, {"state": "FAILED"}]
)
def test_a_clip_that_does_not_arrive_is_not_charged(broken) -> None:
    calls: list[httpx.Request] = []
    provider = _provider(media.MediaKind.VIDEO, _google(calls, **broken))
    with pytest.raises(media.ProviderNotCharged):
        _run(provider, prompt="x", duration_s=6, options={media.EDIT_VIDEO: b"clip"})
    assert not [c for c in calls if c.url.path.endswith("/interactions")]


def test_a_change_costs_what_its_seconds_cost() -> None:
    rates = cost.Rates(video_per_second=0.11)
    assert timeline.repair_price(4.2, rates) == 0.55
    assert timeline.repair_price(10.5, rates) is None and timeline.repair_price(0, rates) is None


def test_a_changed_clip_becomes_the_take_that_plays(studio) -> None:
    studio.write()
    studio.film()
    before = studio.get("timeline")["items"][0]
    shot = before["shot_id"]
    studio.post("repair-shot", 422, shot_id=shot, instruction="x")
    studio.post("repair-shot", 404, shot_id="nothing", instruction="make it blue")
    # The words go through the rights check like any other prompt.
    refused = studio.post("repair-shot", 409, shot_id=shot, instruction="add an Example Brand")
    assert refused["detail"]["status"] == "rights_blocked"
    assert studio.get("timeline")["items"][0]["asset_id"] == before["asset_id"]

    done = studio.post("repair-shot", shot_id=shot, instruction="make the lamp blue")
    now = studio.get("timeline")["items"][0]
    assert now["asset_id"] == done["asset"]["asset_id"] != before["asset_id"]
    assert done["asset"]["metadata"]["repair_of"] == before["asset_id"]
    # The clip before is still there to go back to.
    assert before["asset_id"] in {take["asset_id"] for take in now["takes"]}
    assert "Keep everything else the same" in repair.prompt_for("make it blue.")

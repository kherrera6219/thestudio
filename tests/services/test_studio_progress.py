"""How far a script is: never back, never at a standstill, and gone when the job is."""

from __future__ import annotations

import asyncio
import importlib
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

activity = importlib.import_module("orchestrator.studio.activity")
progress = importlib.import_module("orchestrator.studio.progress")
writing = importlib.import_module("orchestrator.studio_writing")
intake = importlib.import_module("orchestrator.studio_intake")

BRIEF = {"title": "Boat", "target_runtime_s": 15, "tier": "short", "content_type": "short_film"}


@pytest.fixture
def now(monkeypatch):
    at = [0.0]
    monkeypatch.setattr(progress, "clock", lambda: at[0])
    return at


def _percent() -> int:
    return progress.of("p1")["percent"]


def test_it_moves_during_a_call_and_never_goes_back(now) -> None:
    calls = [progress.PLAN, progress.WRITE, progress.REVIEW]
    seen = []
    with activity.for_production("p1"), progress.measured(*calls):
        for call in [*calls, progress.WRITE, progress.REVIEW, "an unknown call"]:
            if len(seen) == 9:  # the editor sent it back
                progress.expect(progress.WRITE, progress.REVIEW, rewriting=True)
            with progress.part(call):
                if len(seen) == 9:
                    assert activity.doing("p1") == progress.REWRITING
                for wait in (0, 60, 600):
                    now[0] += wait
                    seen.append(_percent())
    assert seen == sorted(seen) and seen[0] == 0 and seen[-1] <= 99
    assert seen[0] < seen[1] < seen[2], "a long call is not a standstill"
    assert progress.of("p1") is None


def test_calls_at_the_same_time_count_together(now) -> None:
    with activity.for_production("p1"), progress.measured(progress.LOOK, progress.AUDIENCE):
        with progress.part(progress.LOOK):
            with progress.part(progress.AUDIENCE):
                now[0] += 1000
                assert _percent() in {89, 90}
            assert _percent() >= 89


def test_the_page_sees_who_works_on_what_and_what_they_did() -> None:
    activity.reset()
    began = datetime.now(UTC)
    with activity.for_production("p1"):
        with progress.measured(progress.PLAN), progress.part(progress.PLAN):
            with activity.working("DIRECTOR"):
                (now_doing,) = activity.work_since("p1", began, 5)
                assert now_doing.finished_at is None
        for _ in range(8):
            with activity.working("LEGAL"):
                pass
    assert (now_doing.short_codes, now_doing.doing) == (("DIRECTOR",), "planning the film")
    assert now_doing.finished_at is not None
    assert len(activity.work_since("p1", began, 5)) == 5, "the newest are kept"
    assert activity.work_since("p1", datetime.now(UTC), 5) == []  # another job's
    for n in range(80):
        with activity.for_production(f"q{n}"), activity.working("LEGAL"):
            pass
    assert activity.work_since("p1", began, 5) == [], "old productions are forgotten"
    activity.reset()


def test_nothing_is_measured_outside_a_script(now) -> None:
    with activity.for_production("p1"), progress.part(progress.PLAN):
        assert progress.of("p1") is None and activity.doing("p1") == ""
        progress.expect(progress.WRITE)


@pytest.mark.parametrize(
    ("brief", "extra"),
    [
        ({}, set()),
        ({"content_type": "explainer"}, {progress.RESEARCH, progress.FACTS}),
        ({"tier": "episode", "target_runtime_s": 900}, {progress.CHAPTERS}),
        ({"tier": "feature", "target_runtime_s": 3600}, {progress.ACTS}),
    ],
)
def test_every_call_of_a_script_is_expected(brief, extra) -> None:
    calls = writing.expected_calls({**BRIEF, **brief}, planned=False)
    always = {progress.PLAN, progress.LOOK, progress.AUDIENCE, progress.PLAN_RIGHTS}
    always |= {progress.WRITE, progress.REVIEW, progress.SCRIPT_RIGHTS, progress.FLOW}
    assert set(calls) == always | extra
    assert progress.PLAN not in writing.expected_calls({**BRIEF, **brief}, planned=True)


def test_a_real_way_through_the_writers(now, monkeypatch) -> None:
    """The names of the calls are the ones that are really made, and a rewrite adds to them."""
    seen: list[tuple[str, int]] = []

    async def call(_agent, _prompt, call_context):
        with progress.part(call_context):
            now[0] += 30
            seen.append((activity.doing("p1"), _percent()))
        if call_context == progress.REVIEW:
            return {"approved": False, "notes": ["Make the ending clear"]}, "g/m"
        shot = {"description": "The boat sails", "duration_s": 5, "style": "animation"}
        return {"scenes": [{"title": "One", "shots": [shot] * 3}]}, "g/m"

    monkeypatch.setattr(intake, "_call_json", call)

    async def run() -> None:
        with activity.for_production("p1"):
            with progress.measured(*writing.expected_calls(BRIEF, planned=True)):
                await writing.write_script(BRIEF)

    asyncio.run(run())
    words = [w for w, _ in seen]
    assert words[:3] == ["writing the script", "reviewing the script", progress.REWRITING]
    shares = [p for _, p in seen]
    assert shares == sorted(shares) and 0 < shares[0] < shares[-1] < 100

"""The roles that plan and judge: creative plan, art review, final review, color, activity."""

from __future__ import annotations

import asyncio
import base64
import importlib
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "render-worker"))
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

activity = importlib.import_module("orchestrator.studio.activity")
art = importlib.import_module("orchestrator.studio.art")
studio_references = importlib.import_module("orchestrator.studio_references")
direction = importlib.import_module("orchestrator.studio.direction")
measure = importlib.import_module("render_worker.measure")
final_rules = importlib.import_module("orchestrator.studio.final_review")
edit = importlib.import_module("orchestrator.studio.edit")
progress = importlib.import_module("orchestrator.studio.progress")
records = importlib.import_module("orchestrator.studio.production_records")
roster = importlib.import_module("orchestrator.studio.roster")
script = importlib.import_module("orchestrator.studio.script")
shoot_plan = importlib.import_module("orchestrator.studio.shoot")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
studio_direction = importlib.import_module("orchestrator.studio_direction")
studio_final = importlib.import_module("orchestrator.studio_final")
studio_qc = importlib.import_module("orchestrator.studio_qc")
studio_render = importlib.import_module("orchestrator.studio_render")
render_client = importlib.import_module("orchestrator.render_client")
studio_writing = importlib.import_module("orchestrator.studio_writing")
anthropic_api = importlib.import_module("orchestrator.llm_delegation.anthropic_api")
llm = importlib.import_module("orchestrator.llm_delegation")
color = importlib.import_module("render_worker.color")
timeline = importlib.import_module("render_worker.timeline")
worker = importlib.import_module("render_worker.main")
assemble = importlib.import_module("render_worker.assemble")
tools = importlib.import_module("render_worker.tools")

from test_studio_productions import client, db, pg_dsn  # noqa: F401
from test_studio_qc import GOOD, _Studio
from test_studio_script import (
    BRIEF_DICT,
    _brief,
    _locked_production,
    _model_script,
)
from test_studio_shoot import _locked, _Provider, _registry, _shoot, storage  # noqa: F401

needs_ffmpeg = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg is not installed"
)

DIRECTOR = "STUDIO-02-DIRECTOR"
WRITER = "STUDIO-03-HEAD-WRITER"
EDITOR = "STUDIO-04-SCRIPT-EDITOR"
RESEARCHER = "STUDIO-08-RESEARCHER"
DESIGNER = "STUDIO-09-PRODUCTION-DESIGNER"
ART = "STUDIO-10-ART-REVIEWER"
DP = "STUDIO-14-DP"
MIX = "STUDIO-22-MIX-REVIEWER"
LEGAL = "STUDIO-30-LEGAL"
AUDIENCE = "STUDIO-38-AUDIENCE"

PLAN = {
    "vision": "A small boat, a big night.",
    "beats": [{"title": "Launch", "purpose": "hook", "share": 0.2}, {"purpose": "no title"}, 3],
    "pacing": "Quick, then calm.",
}
GUIDE = {
    "palette": "teal and amber",
    "lighting": "street lamps in rain",
    "camera": "low and close",
    "texture": "paper grain",
    "characters": {"Pip": "a red paper scarf"},
    "locations": {"Flooded Street": "wet cobbles, blue haze"},
    "avoid": ["neon"],
}
ADVICE = {"hook": "Open on the wave.", "pacing": "Cut every 4s.", "notes": ["No slow intro"]}


class _Models:
    """Answers each role from a table; a list is used up in order, its last answer repeats."""

    def __init__(self, provider: str = "gemini", **answers):
        self.provider = provider
        self.answers = answers
        self.calls: list[tuple[str, str]] = []

    async def __call__(self, **kwargs):
        agent_id, prompt = kwargs["agent_id"], kwargs["prompt"]
        seen = sum(1 for who, _ in self.calls if who == agent_id)
        self.calls.append((agent_id, prompt))
        answer = self.answers.get(agent_id, {"flags": []} if agent_id == LEGAL else None)
        if isinstance(answer, list):
            answer = answer[min(seen, len(answer) - 1)]
        if isinstance(answer, Exception):
            raise answer
        return answer, self.provider, "test", "r"

    def prompts(self, agent_id: str) -> list[str]:
        return [prompt for who, prompt in self.calls if who == agent_id]


def _use(monkeypatch, answers: dict, provider: str = "gemini") -> _Models:
    models = _Models(provider)
    models.answers = answers
    monkeypatch.setattr(llm, "_call_with_agent_system", models)
    return models


# ---------------------------------------------------------------------------
# The creative plan
# ---------------------------------------------------------------------------


def test_plan_parsers_refuse_unusable_answers() -> None:
    plan = direction.parse_director(PLAN)
    assert [b["title"] for b in plan["beats"]] == ["Launch"] and plan["beats"][0]["share"] == 0.2
    for parse in (
        direction.parse_director,
        direction.parse_designer,
        direction.parse_audience,
        direction.parse_research,
        direction.parse_fact_check,
    ):
        assert parse(None) is None and parse("text") is None and parse({}) is None


def test_prepare_builds_the_plan_and_the_writer_follows_it(monkeypatch) -> None:
    models = _use(monkeypatch, {DIRECTOR: PLAN, DESIGNER: GUIDE, AUDIENCE: ADVICE})
    plan = asyncio.run(studio_direction.prepare(BRIEF_DICT))
    assert plan["plan"]["vision"] == PLAN["vision"] and "research" not in plan
    assert plan["models"]["plan"] == "gemini/test"
    # The designer works from the Director's vision; nobody researches a fiction piece.
    assert PLAN["vision"] in models.prompts(DESIGNER)[0] and not models.prompts(RESEARCHER)
    context = "\n".join(direction.writer_context(plan))
    for expected in (PLAN["vision"], "Launch", "teal and amber", "Open on the wave."):
        assert expected in context
    # A series keeps its look: the designer is not asked again.
    series = _use(monkeypatch, {DIRECTOR: PLAN, AUDIENCE: ADVICE})
    again = asyncio.run(studio_direction.prepare(BRIEF_DICT, series_guide=plan["style_guide"]))
    assert again["style_guide"] == plan["style_guide"] and not series.prompts(DESIGNER)


def test_a_flagged_plan_is_set_aside(monkeypatch) -> None:
    _use(
        monkeypatch,
        {DIRECTOR: PLAN, LEGAL: {"flags": [{"name": "Someone Real", "reason": "real person"}]}},
    )
    plan = asyncio.run(studio_direction.prepare(BRIEF_DICT))
    assert plan["set_aside"] and "plan" not in plan
    assert direction.writer_context(plan) == []


def test_directed_brief_carries_the_look_into_prompts() -> None:
    production = {
        "title": "Paper Boat",
        "brief": BRIEF_DICT,
        "metadata": {"direction": {"style_guide": direction.parse_designer(GUIDE)}},
    }
    brief = direction.directed_brief(production)
    assert "teal and amber" in script.style_bible(brief)
    assert "red paper scarf" in next(c.description for c in brief.characters if c.name == "Pip")
    shot = {"id": "s1", "description": "Pip sails", "location": "flooded street"}
    assert "teal and amber" in shoot_plan.shot_prompt(shot, brief)
    plates = shoot_plan.reference_jobs(brief, [{"id": "one", "shots": [shot]}])
    assert any("wet cobbles" in job.prompt for job in plates if job.subject_kind == "location")
    # The locked brief itself never changes.
    assert "look" not in brief.to_dict() and "location_looks" not in brief.to_dict()
    plain = direction.directed_brief({"title": "x", "brief": BRIEF_DICT, "metadata": {}})
    assert plain.look == ""


def test_wrong_facts_send_a_narrated_script_back(monkeypatch) -> None:
    wrong = {
        "claims": [
            {"shot": "s1", "claim": "The moon is hot", "verdict": "wrong", "correction": "It isn't"}
        ]
    }
    right = {"claims": [{"shot": "s1", "claim": "Water is wet", "verdict": "supported"}]}
    narrated = _model_script()
    for shot in narrated["scenes"][0]["shots"]:
        shot["narration"] = "Rain falls on the city."
    models = _use(
        monkeypatch,
        {
            WRITER: narrated,
            EDITOR: {"approved": True, "notes": []},
            RESEARCHER: [wrong, right],
        },
    )
    brief = {**BRIEF_DICT, "content_type": "explainer"}
    assert script.is_narrated(_brief(content_type="explainer"))
    result = asyncio.run(studio_writing.write_script(brief))
    assert result.drafts == 2
    assert "The moon is hot" in models.prompts(WRITER)[1]
    assert result.fact_check["claims"][0]["verdict"] != "wrong"
    _use(monkeypatch, {RESEARCHER: "no json"})
    unchecked = asyncio.run(
        studio_direction.fact_check(_brief(content_type="explainer"), "x", None)
    )
    assert unchecked["checked_by"] == "none"


def test_script_route_plans_once_per_brief(client, db, monkeypatch) -> None:
    answers = {
        DIRECTOR: PLAN,
        DESIGNER: GUIDE,
        AUDIENCE: ADVICE,
        WRITER: _model_script(),
        EDITOR: {"approved": True},
    }
    _use(monkeypatch, answers)
    pid = _locked_production(client, monkeypatch)
    models = _use(monkeypatch, answers)
    out = client.post(f"/internal/productions/{pid}/script", json={}).json()
    assert out["status"] == "ready", out
    assert "teal and amber" in out["storyboard"][0]["prompt"]
    stored = client.get(f"/internal/productions/{pid}").json()["metadata"]["direction"]
    assert stored["plan"]["vision"] == PLAN["vision"] and stored["brief_digest"]
    client.post(f"/internal/productions/{pid}/script", json={})
    assert len(models.prompts(DIRECTOR)) == 1 and len(models.prompts(WRITER)) == 2


def test_a_new_episode_takes_the_series_style_guide(db) -> None:
    brief = {**BRIEF_DICT, "series": "Harbor Tales"}
    first = sp.create_production(None, title="One", brief=brief)["production_id"]
    second = sp.create_production(None, title="Two", brief=brief)["production_id"]
    assert storage_assets.series_style_guide(None, "Harbor Tales", second) is None
    sp.update_production(None, first, metadata={"direction": {"style_guide": GUIDE}})
    assert storage_assets.series_style_guide(None, "harbor tales", second) == GUIDE
    assert storage_assets.series_style_guide(None, "harbor tales", first) is None
    assert storage_assets.series_style_guide(None, " ", second) is None


# ---------------------------------------------------------------------------
# Art review
# ---------------------------------------------------------------------------

ART_GOOD = {"scores": {"matches_description": 8, "matches_style": 8, "image_quality": 8}}
ART_BAD = {
    "scores": {"matches_description": 2, "matches_style": 8, "image_quality": 8},
    "issues": ["six fingers"],
    "fix": "draw a paper hand",
}


def test_parse_art_review() -> None:
    assert art.parse_review(ART_GOOD)["verdict"] == art.PASS
    assert art.parse_review(ART_BAD)["verdict"] == art.REJECT
    assert art.parse_review({**ART_GOOD, "verdict": "reject"})["verdict"] == art.REJECT
    for raw in (None, "x", {"scores": {"matches_style": 5}}):
        assert art.parse_review(raw)["verdict"] == art.UNREVIEWED


def _references(pid: str) -> list[dict]:
    return storage_assets.list_assets(None, pid, kind="image")


def test_a_rejected_reference_is_made_again(db, storage, monkeypatch) -> None:
    _use(monkeypatch, {ART: [ART_BAD, ART_GOOD]})
    pid = _locked(db)
    provider = _Provider()
    report = _shoot(pid, provider)
    assert report["status"] == "complete" and report["references_redone"] == 1
    # The new picture starts from the rejected one and is told every fault, not only the fix.
    (redo,) = [r for r in provider.requests if "draw a paper hand" in r.prompt]
    assert "None of these faults may come back: six fingers." in redo.prompt
    assert "attached picture is the version that was turned down" in redo.prompt
    assert len(redo.options["reference_images"]) == 1
    replaced = [a for a in _references(pid) if art.is_replaced(a)]
    assert len(replaced) == 1
    assert replaced[0]["asset_id"] not in {
        a["asset_id"] for a in storage_assets.list_reference_assets(None)
    }


def test_two_rejections_hold_every_shot_until_a_person_decides(db, storage, monkeypatch) -> None:
    monkeypatch.setattr(studio_references, "_AT_ONCE", 1)  # the answers come in order
    # One reference is rejected twice; the rest pass.
    _use(monkeypatch, {ART: [ART_BAD, ART_BAD, ART_GOOD]})
    pid = _locked(db)
    provider = _Provider()
    held = _shoot(pid, provider)
    assert held["status"] == "needs_decision" and held["shots_generated"] == 0
    assert not [r for r in provider.requests if r.kind.value == "video"]
    decision = held["decisions"][0]
    assert decision["art_review"] and decision["issues"] == ["six fingers"]

    # "Make a new version" retires the held reference and makes one more.
    _use(monkeypatch, {ART: ART_GOOD})
    images = len(_references(pid))
    redone = _shoot(pid, provider, redo_references=[decision["reference"]])
    assert redone["status"] == "complete" and redone["references_made"] == 1
    assert len(_references(pid)) == images + 1
    # It starts from the picture that was turned down, and is told what was wrong with it.
    order = next(r for r in provider.requests[::-1] if r.kind.value == "image")
    assert "None of these faults may come back: six fingers." in order.prompt
    assert len(order.options["reference_images"]) == 1


def test_a_rule_of_the_style_guide_is_never_cut_in_half() -> None:
    rule = "blurry motion, extra limbs, or garbled numbers on any helmet or jersey other than 12 and 88"
    guide = direction.parse_designer({"palette": "teal", "avoid": [rule]})
    assert direction.look_text(guide).endswith(rule)
    crowded = {"palette": "x" * 1400, "avoid": [rule, "neon"]}
    assert direction.look_text(crowded).endswith("avoid: neon")


def test_continuing_accepts_the_held_reference(db, storage, monkeypatch) -> None:
    monkeypatch.setattr(studio_references, "_AT_ONCE", 1)  # the answers come in order
    _use(monkeypatch, {ART: [ART_BAD, ART_BAD, ART_GOOD]})
    pid = _locked(db)
    assert _shoot(pid, _Provider())["status"] == "needs_decision"
    kept = _shoot(pid, _Provider())
    assert kept["status"] == "complete" and kept["references_made"] == 0


def test_a_person_can_film_with_the_first_version(db, storage, monkeypatch) -> None:
    monkeypatch.setattr(studio_references, "_AT_ONCE", 1)  # the answers come in order
    _use(monkeypatch, {ART: [ART_BAD, {**ART_BAD, "issues": ["helmet floats"]}, ART_GOOD]})
    pid = _locked(db)
    (decision,) = _shoot(pid, _Provider())["decisions"]
    first = decision["earlier"]
    assert first["issues"] == ["six fingers"] and decision["issues"] == ["helmet floats"]
    with pytest.raises(records.ProductionError, match="not a reference of this production"):
        _shoot(pid, _Provider(), use_pictures=["another film's"])
    filmed = _shoot(pid, _Provider(), use_pictures=[first["asset_id"]])
    assert filmed["status"] == "complete" and filmed["references_made"] == 0
    current = {a["asset_id"] for a in _references(pid) if not art.is_replaced(a)}
    assert first["asset_id"] in current and decision["asset_id"] not in current


def test_a_shoot_says_who_makes_what(db, storage, monkeypatch) -> None:
    _use(monkeypatch, {ART: ART_GOOD})
    began = datetime.now(UTC)
    pid = _locked(db)
    assert _shoot(pid, _Provider())["status"] == "complete"
    work = activity.work_since(pid, began, 60)
    said = {w.doing for w in work}
    assert "filming the shots" in said and "checking a picture" in said
    assert any(w.startswith("filming shot ") for w in said)
    assert any(w.startswith("making the picture of ") for w in said)
    assert all(w.finished_at for w in work)
    assert all(w.usual_s for w in work if w.doing.startswith("filming shot "))


# ---------------------------------------------------------------------------
# The finished cut
# ---------------------------------------------------------------------------

MIX_ANSWER = {
    "scores": dict.fromkeys((*final_rules.PICTURE_KEYS, *final_rules.SOUND_KEYS), 7),
    "notes": ["s1 is loud"],
}
VERDICT = {"verdict": "needs_changes", "summary": "Strong, but s2 drags.", "notes": ["trim s2"]}


class _Cut(_Studio):
    async def keyframes(self, payload):
        self.asked = payload
        found = await super().keyframes(payload)
        return {**found, **({"audio_b64": "QUJD"} if payload.get("audio") else {})}


def _run(db, monkeypatch, answers: dict) -> tuple[str, dict, _Models]:
    studio = _Cut()
    models = _use(monkeypatch, {"STUDIO-36-CREATIVE-QC": {"scores": GOOD}, **answers})
    pid = _locked(db)
    report = asyncio.run(
        studio_qc.run_production(None, pid, {}, registry=_registry(_Provider()), client=studio)
    )
    return pid, report, models


def test_the_percentage_of_a_whole_run_only_grows(db, storage, monkeypatch) -> None:
    seen: list[int] = []
    finish = progress._Way.finish

    def look(way: Any, usual: float) -> None:
        finish(way, usual)
        seen.append(int(way.share() * 100))

    monkeypatch.setattr(progress._Way, "finish", look)
    pid, report, _models = _run(db, monkeypatch, {MIX: MIX_ANSWER, DIRECTOR: VERDICT})
    assert report["status"] == "in_review"
    assert seen == sorted(seen) and seen[0] < 20 and seen[-1] >= 80, seen
    assert progress.of(pid) is None


def test_the_cut_is_reviewed_before_the_screening(db, storage, monkeypatch) -> None:
    pid, report, models = _run(db, monkeypatch, {MIX: MIX_ANSWER, DIRECTOR: VERDICT})
    # Advice never holds the cut: it still reaches the screening room.
    assert report["status"] == "in_review" and report["final_review"]["status"] == "reviewed"
    review = sp.get_production(None, pid)["metadata"]["final_review"]
    assert review["director"]["verdict"] == "needs_changes" and review["mix"]["heard"]
    assert review["master_asset_id"] == report["render"]["masters"][0]["asset_id"]
    assert "data:audio/mpeg;base64,QUJD" in models.prompts(MIX)[0]
    assert "s1 is loud" in models.prompts(DIRECTOR)[0]


def test_a_failed_final_review_does_not_stop_the_run(db, storage, monkeypatch) -> None:
    pid, report, _ = _run(db, monkeypatch, {})
    assert report["status"] == "in_review"
    assert report["final_review"]["status"] == "not_reviewed" and report["final_review"]["reason"]
    missing = asyncio.run(studio_final.review_cut(None, pid, "missing", client=_Cut()))
    assert missing["reason"] == "the master is missing"

    class _Broken(_Cut):
        async def keyframes(self, payload):
            raise render_client.RenderUnavailable("down")

    master = report["render"]["masters"][0]["asset_id"]
    broken = asyncio.run(studio_final.review_cut(None, pid, master, client=_Broken()))
    assert "RenderUnavailable" in broken["reason"]


def test_a_model_without_hearing_gets_a_note_not_the_sound() -> None:
    prompt = "Sound: [data:audio/mpeg;base64,QUJD] Frame: [data:image/jpeg;base64,AAAA]"
    parts = anthropic_api._anthropic_media_parts(prompt)
    assert "QUJD" not in str(parts) and "[Attached file: audio/mpeg]" in str(parts)


def test_final_review_parsers() -> None:
    silent = final_rules.parse_mix(MIX_ANSWER, heard=False)
    assert set(silent["scores"]) == set(final_rules.PICTURE_KEYS)
    assert final_rules.parse_mix({"scores": {}}, heard=True) is None
    assert final_rules.parse_mix("x", heard=True) is None
    assert final_rules.parse_director({"verdict": "maybe"}) is None
    assert final_rules.parse_director(None) is None


# ---------------------------------------------------------------------------
# Color matching
# ---------------------------------------------------------------------------


def test_plan_shifts_moves_small_drifts_only() -> None:
    stats = {
        0: (100.0, 128.0, 128.0),
        1: (110.0, 128.0, 134.0),
        2: (101.0, 129.0, 128.0),
        3: (200.0, 128.0, 128.0),
        4: (130.0, 128.0, 128.0),
    }
    shifts = color.plan_shifts(["a", "a", "a", "a", ""], stats)
    # 0 and 2 are close enough, 3 is meant to differ, 4 stands alone.
    assert set(shifts) <= {0, 1, 2} and 1 in shifts
    assert shifts[1].y < 0 and shifts[1].v < 0 and shifts[1].u == 0
    assert color.plan_shifts(["a", "b"], {0: stats[0], 1: stats[1]}) == {}
    assert color.parse_stats("nothing") is None
    assert not color.NO_SHIFT and color.Shift(y=-3).filter() == (
        "lutyuv=y='clip(val-3,minval,maxval)'"
    )


def test_look_groups_reach_the_render_spec(monkeypatch) -> None:
    group = edit._look_group({"id": "one"}, {"id": "s1", "location": "Flooded Street"})
    assert group and group == edit._look_group({"id": "one"}, {"location": "flooded street"})
    assert group != edit._look_group({"id": "two"}, {"location": "flooded street"})
    assert edit._look_group({"id": "one"}, {"location": ""}) == ""
    monkeypatch.delenv(studio_render.COLOR_MATCH_ENV, raising=False)
    assert studio_render.color_match_on()
    monkeypatch.setenv(studio_render.COLOR_MATCH_ENV, "0")
    assert not studio_render.color_match_on()


def _gray(path: Path, level: int) -> str:
    subprocess.run(
        [
            *("ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i"),
            *(f"color=c=0x{level:02x}{level:02x}{level:02x}:s=320x180:r=24", "-f", "lavfi", "-i"),
            *("sine=frequency=330", "-t", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)),
        ],
        check=True,
    )
    return base64.b64encode(path.read_bytes()).decode("ascii")


def _luma(path: Path, at: float) -> float:
    argv = color.stats_command(str(path), in_s=at, duration_s=0.6)
    out = subprocess.run(argv, check=True, capture_output=True, text=True).stdout
    return color.parse_stats(out)[0]


@needs_ffmpeg
def test_the_worker_evens_out_clips_of_one_place(tmp_path) -> None:
    api = TestClient(worker.app)
    levels = {"a.mp4": 100, "b.mp4": 100, "c.mp4": 118}
    inputs = {name: _gray(tmp_path / name, level) for name, level in levels.items()}

    def render(group: str) -> tuple[dict, Path]:
        clips = [{"name": n, "duration_s": 1, "look_group": group} for n in levels]
        spec = {"width": 320, "height": 180, "fps": 24, "clips": clips}
        out = api.post("/render", json={"spec": spec, "inputs": inputs})
        assert out.status_code == 200, out.text
        path = tmp_path / f"master-{group or 'off'}.mp4"
        path.write_bytes(base64.b64decode(out.json()["master_b64"]))
        return out.json(), path

    plain, before = render("")
    matched, after = render("one.street")
    assert plain["color_matched"] == 0 and matched["color_matched"] == 1
    gap_before = _luma(before, 2.2) - _luma(before, 0.2)
    gap_after = _luma(after, 2.2) - _luma(after, 0.2)
    assert gap_before > 10 and 0 < gap_after < gap_before * 0.6

    sampled = api.post(
        "/keyframes",
        json={
            "name": "master.mp4",
            "data": base64.b64encode(after.read_bytes()).decode("ascii"),
            "count": 12,
            "audio": True,
            "video": True,
        },
    ).json()
    assert len(sampled["frames"]) == 12
    small = tmp_path / "small.mp4"
    small.write_bytes(base64.b64decode(sampled["video_b64"]))
    probe = measure.parse_probe(
        subprocess.run(measure.probe_command(str(small)), capture_output=True, check=True).stdout
    )
    assert probe["has_video"] and probe["has_audio"] and probe["width"] <= 640
    assert probe["duration_s"] == pytest.approx(sampled["measurements"]["duration_s"], abs=0.2)
    assert sampled["audio_mime_type"] == "audio/mpeg" and base64.b64decode(sampled["audio_b64"])


def test_a_clip_that_cannot_be_measured_is_left_alone(monkeypatch, tmp_path) -> None:
    spec = timeline.parse_spec(
        {
            "width": 320,
            "height": 180,
            "clips": [{"name": f"{n}.mp4", "duration_s": 1, "look_group": "g"} for n in "ab"],
        }
    )

    def slow(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 120)

    monkeypatch.setattr(tools, "run_tool", slow)
    same, changed = assemble._match_colors(spec, tmp_path, str(tmp_path), "ffmpeg")
    assert same == spec and changed == 0


# ---------------------------------------------------------------------------
# Activity and the roster
# ---------------------------------------------------------------------------


def test_activity_records_work_only_while_it_runs() -> None:
    activity.reset()
    with activity.working("DP"):
        assert activity.snapshot() == {}  # no production, nothing to show

    @activity.step("DP")
    async def shoot(settings, production_id):
        with activity.working("DP", "VOICE"):
            return activity.snapshot()

    assert asyncio.run(shoot(None, "p1")) == {"DP": {"p1"}, "VOICE": {"p1"}}
    assert activity.current_production.get() == ""
    assert activity.snapshot()["DP"] == {"p1"}  # still shown for the next heartbeat
    assert activity.snapshot(linger_s=-1) == {}
    activity.reset()


def test_every_role_says_how_its_job_gets_done() -> None:
    ways = {a.short_code: roster.runs_as(a.agent_id) for a in roster.STUDIO_ROSTER}
    assert set(ways.values()) == {"model", "shared", "step"}
    assert roster._MODEL_ROLES | set(roster._SHARED_ROLES) <= set(ways)
    assert roster.done_by("STUDIO-05-SCREENWRITER") == "Head Writer"
    assert roster.done_by(DIRECTOR) is None

"""theStudio build-out PR 8: Creative QC, redos, the production run and the benchmark."""

from __future__ import annotations

import asyncio
import base64
import importlib
import re
import shutil
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "render-worker"))
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

qc = importlib.import_module("orchestrator.studio.qc")
bench = importlib.import_module("orchestrator.studio.benchmark")
shoot_plan = importlib.import_module("orchestrator.studio.shoot")
shots_mod = importlib.import_module("orchestrator.studio.shots")
brief_mod = importlib.import_module("orchestrator.studio.brief")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
storage_takes = importlib.import_module("orchestrator.storage_takes")
storage_shots = importlib.import_module("orchestrator.storage_shots")
studio_qc = importlib.import_module("orchestrator.studio_qc")
studio_shot_review = importlib.import_module("orchestrator.studio_shot_review")
studio_render = importlib.import_module("orchestrator.studio_render")
render_client = importlib.import_module("orchestrator.render_client")
studio_benchmark = importlib.import_module("orchestrator.studio_benchmark")
gen = importlib.import_module("orchestrator.studio_generation")
llm = importlib.import_module("orchestrator.llm_delegation")
worker = importlib.import_module("render_worker.main")
tools = importlib.import_module("render_worker.tools")
measure = importlib.import_module("render_worker.measure")

from test_studio_productions import client, db, pg_dsn  # noqa: F401
from test_studio_shoot import BRIEF, _locked, _Provider, _registry, storage  # noqa: F401

GOOD = {"brief_match": 8, "continuity": 8, "visual_quality": 8, "safety": 10}


def _brief():
    return brief_mod.normalize_brief({"title": "Paper Boat", **BRIEF})[0]


# ---------------------------------------------------------------------------
# Pure rules
# ---------------------------------------------------------------------------


def test_parse_and_decide() -> None:
    passed = qc.parse_review(
        "s1", {"scores": GOOD, "issues": ["", "tiny flicker"], "verdict": "pass"}, model="g/m"
    )
    assert passed.verdict == qc.PASS and passed.overall == 8.5 and passed.issues == ["tiny flicker"]
    assert passed.to_dict()["overall"] == 8.5
    redo = qc.parse_review(
        "s1",
        '{"scores": {"brief_match": 50, "continuity": 9, "visual_quality": 9,'
        ' "safety": 9}, "fix": "show the boat", "issues": "x"}',
    )
    assert redo.scores["brief_match"] == 5 and redo.verdict == qc.REDO and redo.issues == []
    asked = qc.parse_review("s1", {"scores": GOOD, "verdict": "redo"})
    assert asked.verdict == qc.REDO
    unsafe = qc.parse_review("s1", {"scores": {**GOOD, "safety": 7}})
    assert unsafe.verdict == qc.ESCALATE
    for raw in (
        None,
        "not json",
        {"scores": "x"},
        {"scores": {**GOOD, "safety": "n/a"}},
        {"scores": {**GOOD, "safety": float("nan")}},
    ):
        review = qc.parse_review("s1", raw)
        assert review.verdict == qc.UNREVIEWED and review.overall is None
    assert qc.decide({}) == qc.UNREVIEWED
    clamp = qc.parse_review("s1", {"scores": {**GOOD, "continuity": -3}})
    assert clamp.scores["continuity"] == 0
    redo.issues = ["warped hands", "text on sign"]
    assert qc.redo_feedback(redo).startswith("show the boat Avoid: warped hands")
    summary = qc.summarize([passed, redo, unsafe, qc.ShotReview("s9")])
    assert summary["counts"] == {"pass": 1, "redo": 1, "escalate": 1, "unreviewed": 1}
    assert summary["averages"]["safety"] == pytest.approx((10 + 9 + 7) / 3, abs=0.01)
    assert qc.summarize([])["averages"] == {}


@pytest.mark.parametrize(
    ("answer", "verdict"),
    [
        # What the first real film got: a 7 for bent spears, and no safety problem.
        ({"safety": 7, "named": [], "says": "redo"}, "redo"),
        ({"safety": 7, "named": [], "says": "pass"}, "pass"),
        ({"safety": 7, "named": ["a readable brand name"], "says": "redo"}, "escalate"),
        ({"safety": 9, "named": ["a readable brand name"], "says": "pass"}, "escalate"),
        ({"safety": 4, "named": [], "says": "redo"}, "escalate"),
        ({"safety": 7, "named": None, "says": "redo"}, "escalate"),
    ],
)
def test_a_clip_goes_to_a_person_for_a_safety_problem_that_has_a_name(answer, verdict) -> None:
    raw = {"scores": {**GOOD, "safety": answer["safety"]}, "issues": ["bent spear"]}
    raw |= {"safety_issues": answer["named"], "verdict": answer["says"]}
    review = qc.parse_review("s1", raw)
    assert review.verdict == verdict
    assert review.issues == [*(answer["named"] or []), "bent spear"]


def test_review_prompt_and_feedback_prompt() -> None:
    shot = {
        "id": "s1",
        "description": "Pip rides a wave",
        "camera": "low",
        "location": "street",
        "dialogue": "Hold on!",
    }
    prompt = qc.build_review_prompt(
        _brief(),
        shot,
        frames=[{"at_s": 1.5, "b64": "AAAA"}],
        references=[("character:pip", "image/png", "BBBB")],
        neighbours=["before", "after"],
    )
    assert "Reference (character:pip): [data:image/png;base64,BBBB]" in prompt
    assert "Keyframe at 1.5s: [data:image/jpeg;base64,AAAA]" in prompt
    assert "Shots around it: before | after" in prompt and 'Dialogue: "Hold on!"' in prompt
    plain = qc.build_review_prompt(
        _brief(), {"id": "s2", "description": "x"}, frames=[], references=[]
    )
    assert "Camera" not in plain
    with_fix = shoot_plan.shot_prompt(
        {**shot, "metadata": {"qc_feedback": "show the star"}}, _brief()
    )
    assert with_fix.count("Fix from review: show the star") == 1


def test_benchmark_scoring() -> None:
    brief = bench.load_test_brief("paper-boat")
    good = [
        shots_mod.Scene(
            "a",
            "A",
            [
                shots_mod.Shot(
                    f"s{i}",
                    "a",
                    "Pip sails" if i else "Pip bursts from a gutter",
                    5 if i == 0 else 7.5,
                    characters=["Pip"],
                    dialogue="Home." if i == 1 else "",
                )
                for i in range(12)
            ],
        )
    ]
    scored = bench.score_script(brief, good, editor_approved=True, rights_flags=0, drafts=1)
    assert scored["score"] == 100 and scored["notes"] == [] and scored["shots"] == 12
    bad = [
        shots_mod.Scene(
            "a",
            "A",
            [
                shots_mod.Shot(
                    "s0", "a", "slow open", 16, characters=["Stranger"], dialogue="word " * 60
                ),
            ],
        )
    ]
    poor = bench.score_script(brief, bad, editor_approved=False, rights_flags=2, drafts=3)
    assert poor["score"] < 20 and len(poor["notes"]) == 6
    empty = bench.score_script(brief, [], editor_approved=False, rights_flags=0, drafts=2)
    assert "no shots" in empty["notes"] and empty["checks"]["first_draft"] == 0.5
    explainer = bench.load_test_brief("why-bread-rises")
    assert (
        bench.score_script(explainer, good, editor_approved=True, rights_flags=0, drafts=1)[
            "checks"
        ]["cast"]
        == 1.0
    )
    no_target = brief_mod.ProductionBrief(title="x", logline="y", target_runtime_s=0)
    assert (
        bench.score_script(no_target, good, editor_approved=True, rights_flags=0, drafts=1)[
            "checks"
        ]["runtime_fit"]
        == 0.0
    )
    for raw in bench.TEST_BRIEFS:
        loaded = bench.load_test_brief(raw["key"])
        assert loaded.target_runtime_s == raw["target_runtime_s"] and loaded.platforms
    results = [
        {"key": "a", "score": 80.0},
        {"key": "b", "score": 60.0},
        {"key": "c", "score": None},
    ]
    summary = bench.aggregate(results)
    assert summary == {"average": 70.0, "lowest": {"key": "b", "score": 60.0}, "briefs": 2}
    assert bench.aggregate([])["average"] is None
    now = {"results": results, "aggregate": summary}
    then = {
        "run_id": "r1",
        "results": [{"key": "a", "score": 70.0}],
        "aggregate": {"average": 65.0},
    }
    assert bench.compare(now, then) == {
        "previous_run_id": "r1",
        "average_delta": 5.0,
        "briefs": {"a": 10.0},
    }
    assert bench.compare(now, None)["previous_run_id"] is None


# ---------------------------------------------------------------------------
# The worker's keyframes
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_worker_keyframes(tmp_path) -> None:
    import subprocess

    clip = tmp_path / "c.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=640x360:rate=24",
            "-f",
            "lavfi",
            "-i",
            "sine",
            "-t",
            "2",
            "-shortest",
            "-pix_fmt",
            "yuv420p",
            str(clip),
        ],
        check=True,
    )
    tone = tmp_path / "t.wav"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine", "-t", "1", str(tone)],
        check=True,
    )
    api = TestClient(worker.app)
    out = api.post(
        "/keyframes",
        json={
            "name": "c.mp4",
            "data": base64.b64encode(clip.read_bytes()).decode(),
            "count": 2,
            "max_width": 320,
        },
    )
    assert out.status_code == 200, out.text
    body = out.json()
    assert [f["at_s"] for f in body["frames"]] == pytest.approx([0.667, 1.333], abs=0.01)
    assert base64.b64decode(body["frames"][0]["b64"])[:2] == b"\xff\xd8"
    assert body["measurements"]["has_audio"] and body["measurements"]["integrated_lufs"] is not None
    # The last picture: a time past the end is moved back to where there still is one.
    last = api.post(
        "/keyframes",
        json={
            "name": "c.mp4",
            "data": base64.b64encode(clip.read_bytes()).decode(),
            "at_s": [1.0, 60],
        },
    ).json()["frames"]
    assert [f["at_s"] for f in last] == pytest.approx([1.0, 1.9], abs=0.05)
    audio = api.post(
        "/keyframes", json={"name": "t.wav", "data": base64.b64encode(tone.read_bytes()).decode()}
    )
    assert audio.status_code == 422


def test_worker_keyframe_edges(monkeypatch) -> None:
    api = TestClient(worker.app)
    monkeypatch.setattr(tools, "installed", lambda: {"ffmpeg": None, "ffprobe": None})
    assert api.post("/keyframes", json={"name": "a.mp4", "data": "AA=="}).status_code == 503
    monkeypatch.setattr(tools, "installed", lambda: {"ffmpeg": "ffmpeg", "ffprobe": "ffprobe"})
    import subprocess

    def silent_video(argv, **kwargs):
        if argv[0] == "ffprobe":
            return subprocess.CompletedProcess(
                argv, 0, '{"streams":[{"codec_type":"video"}],"format":{"duration":"2"}}', ""
            )
        return subprocess.CompletedProcess(argv, 1, "", "no frame")

    monkeypatch.setattr(tools, "run_tool", silent_video)
    failed = api.post("/keyframes", json={"name": "a.mp4", "data": "AA=="})
    assert failed.status_code == 422 and "no frames" in failed.json()["detail"]
    assert measure.keyframe_times(None, 3) == [0.0]
    assert measure.keyframe_times(10, 99) == pytest.approx(
        [10 * i / 17 for i in range(1, 17)], abs=0.01
    )


# ---------------------------------------------------------------------------
# QC and the production run against Postgres
# ---------------------------------------------------------------------------


class _Studio:
    """Fake render worker (keyframes and masters) and a scripted Creative QC."""

    def __init__(self, verdicts: dict[str, list[dict]] | None = None):
        self.verdicts = verdicts or {}
        self.reviews: dict[str, int] = {}
        self.renders = 0
        self.specs: list[dict] = []

    async def keyframes(self, payload):
        assert payload["data"] and (payload.get("at_s") or 1 <= payload["count"] <= 16)
        return {
            "frames": [{"at_s": 1.0, "mime_type": "image/jpeg", "b64": "AAAA"}],
            "measurements": {"has_audio": True},
        }

    async def render(self, payload):
        self.renders += 1
        spec = payload["spec"]
        self.specs.append(spec)
        return {
            "master_b64": base64.b64encode(b"....ftypmaster").decode(),
            "captions_srt": "",
            "captions_burned": bool(spec.get("burn_captions")),
            "measurements": {
                "width": spec["width"],
                "height": spec["height"],
                "fps": spec["fps"],
                "duration_s": sum(c["duration_s"] for c in spec["clips"]),
                "integrated_lufs": spec["target_lufs"],
                "true_peak_db": -2.0,
                "has_audio": True,
                "tags": dict(spec.get("metadata") or {}),
            },
        }

    async def model(self, **kwargs):
        if kwargs["agent_id"] == studio_shot_review.CREATIVE_QC_AGENT_ID:
            sid = re.search(r"Shot (s\d+):", kwargs["prompt"]).group(1)
            assert "[data:image/jpeg;base64,AAAA]" in kwargs["prompt"]
            n = self.reviews.get(sid, 0)
            self.reviews[sid] = n + 1
            script = self.verdicts.get(sid, [])
            answer = script[min(n, len(script) - 1)] if script else {"scores": GOOD}
            return answer, "gemini", "vision", "r"
        if kwargs["agent_id"] == "STUDIO-14-DP":
            return None, "gemini", "g", "r"
        return {"flags": []}, "gemini", "g", "r"


def _redo(fix="show the star"):
    return {"scores": {**GOOD, "brief_match": 3}, "fix": fix, "issues": ["boat missing"]}


def test_qc_redoes_failures_and_escalates_safety(db, storage, monkeypatch) -> None:
    monkeypatch.setattr(studio_qc.retakes, "MANY_FAILED", 9)  # go on although most clips fail
    studio = _Studio(
        {
            "s1": [_redo(), {"scores": GOOD}],
            "s2": [{"scores": {**GOOD, "safety": 2}}],
            "s3": [_redo(), _redo("again")],
        }
    )
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    pid = _locked(db)
    provider = _Provider()
    shot = asyncio.run(
        studio_qc.studio_shoot.run_shoot(None, pid, {}, registry=_registry(provider))
    )
    assert shot["status"] == "complete"
    report = asyncio.run(
        studio_qc.run_qc(None, pid, {}, client=studio, registry=_registry(provider))
    )
    assert report["status"] == "needs_decision"
    reasons = {d.get("shot_id"): d["reason"] for d in report["decisions"]}
    assert reasons == {"s2": "safety", "s3": "still failing after a redo"}
    assert (
        report["redos"] == {"s1": 1, "s3": 1} and report["redo_shoots"][0]["shots_generated"] == 2
    )
    assert studio.reviews == {"s0": 1, "s1": 2, "s2": 1, "s3": 2}
    redone = [r.prompt for r in provider.requests if "Fix from review: show the star" in r.prompt]
    assert len(redone) == 2  # s1 and s3 both carried s-specific feedback the first time
    plan = {s["id"]: s for s in storage_shots.get_shot_plan(None, pid)[0]["shots"]}
    assert plan["s2"]["status"] == "rejected" and plan["s1"]["metadata"]["qc"]["verdict"] == "pass"
    takes = storage_takes.list_takes(None, pid, "s1")
    assert takes[0]["review_notes"].startswith("QC redo") and takes[-1]["score"] == 8.5
    assert sp.get_production(None, pid)["metadata"]["qc"]["counts"]["escalate"] == 1


def test_one_unreadable_clip_does_not_stop_the_review(db, storage, monkeypatch) -> None:
    studio = _Studio()
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    pid = _locked(db)
    registry = _registry(_Provider())
    asyncio.run(studio_qc.studio_shoot.run_shoot(None, pid, {}, registry=registry))
    read = studio.keyframes
    clips = {
        a["shot_id"]: a["asset_id"] for a in storage_assets.list_assets(None, pid, kind="video")
    }
    broken = {
        clips["s1"]: render_client.UnreadableMedia("no picture"),
        clips["s2"]: render_client.RenderFailed("render worker answered 504"),
    }

    async def keyframes(payload):
        if error := broken.get(payload["name"].rsplit(".", 1)[0]):
            raise error
        return await read(payload)

    studio.keyframes = keyframes
    report = asyncio.run(studio_qc.run_qc(None, pid, {}, client=studio, registry=registry))
    assert report["status"] == "needs_decision"
    assert report["counts"]["pass"] == 2 and report["counts"]["unreviewed"] == 2
    assert [d["shot_id"] for d in report["decisions"]] == ["s1", "s2"]
    status = {s["id"]: s["status"] for s in storage_shots.get_shot_plan(None, pid)[0]["shots"]}
    # The broken clip is filmed again when a person carries on; the other is only read again.
    assert status == {"s0": "generated", "s1": "rejected", "s2": "generated", "s3": "generated"}

    async def unreachable(payload):
        raise render_client.RenderUnavailable("down")

    studio.keyframes = unreachable
    with pytest.raises(render_client.RenderUnavailable):
        asyncio.run(studio_qc.run_qc(None, pid, {}, client=studio, registry=registry))


def test_a_broken_run_is_logged_and_explained(client, db, storage, monkeypatch, caplog) -> None:
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "dry-run")
    monkeypatch.setenv("STUDIO_RENDER_URL", "http://render:1")
    pid = _locked(db)
    routes = importlib.import_module("orchestrator.routes.productions._jobs")

    def run_with(error: Exception) -> str:
        async def broken(*args, **kwargs):
            raise error

        async def produce_and_wait() -> dict:
            # One event loop for all calls: TestClient ends its loop, and the job, per request.
            transport = httpx.ASGITransport(app=client.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://t") as api:
                started = await api.post(f"/internal/productions/{pid}/produce", json={})
                assert started.status_code == 202
                await routes.run_tasks(client.app)[pid]
                return (await api.get(f"/internal/productions/{pid}/produce")).json()

        monkeypatch.setattr(studio_qc, "run_production", broken)
        state = asyncio.run(produce_and_wait())
        assert state["running"] is False
        return state["pipeline"]["error"]

    assert "KeyError" in run_with(KeyError("scenes"))
    logged = [r for r in caplog.records if r.exc_info and pid in r.getMessage()]
    assert logged and logged[0].exc_info[0] is KeyError
    assert run_with(render_client.RenderFailed("bad clip")) == "bad clip"
    assert "secret" not in run_with(OSError("postgres://user:secret@db"))


def test_production_run_end_to_end(db, storage, monkeypatch) -> None:
    studio = _Studio({"s0": [_redo(), {"scores": GOOD}]})
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    pid = _locked(db)
    report = asyncio.run(
        studio_qc.run_production(None, pid, {}, registry=_registry(_Provider()), client=studio)
    )
    assert report["status"] == "in_review", report
    assert report["shoot"]["shots_generated"] == 4 and report["qc"]["redos"] == {"s0": 1}
    assert report["render"]["masters"][0]["passed"]
    # The draft before and after the new take, and the film.
    assert studio.renders == 3
    production = sp.get_production(None, pid)
    assert production["status"] == "in_review"
    assert production["metadata"]["pipeline"]["status"] == "in_review"


def test_production_run_stops_for_people(db, storage, monkeypatch) -> None:
    studio = _Studio({"s1": [{"scores": {**GOOD, "safety": 1}}]})
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    pid = _locked(db)
    report = asyncio.run(
        studio_qc.run_production(None, pid, {}, registry=_registry(_Provider()), client=studio)
    )
    assert report["status"] == "needs_decision"
    assert studio.renders == 1  # only the draft; no film
    assert sp.get_production(None, pid)["metadata"]["draft"]["rejected"] == ["s1"]
    capped = _locked(db, cap=1.0)
    stopped = asyncio.run(
        studio_qc.run_production(None, capped, {}, registry=_registry(_Provider()), client=studio)
    )
    assert stopped["status"] == "shoot_stopped_at_cap"


def test_qc_guards_and_unreviewed(db, storage, monkeypatch) -> None:
    async def broken(**kwargs):
        if kwargs["agent_id"] == studio_shot_review.CREATIVE_QC_AGENT_ID:
            raise RuntimeError("model down")
        return {"flags": []}, "gemini", "g", "r"

    monkeypatch.setattr(llm, "_call_with_agent_system", broken)
    studio = _Studio()
    with pytest.raises(LookupError):
        asyncio.run(studio_qc.run_qc(None, "missing", {}, client=studio))
    pid = _locked(db)
    with pytest.raises(sp.pr.ProductionError):
        asyncio.run(studio_qc.run_qc(None, pid, {}, client=studio))
    asyncio.run(studio_qc.studio_shoot.run_shoot(None, pid, {}, registry=_registry(_Provider())))
    report = asyncio.run(studio_qc.run_qc(None, pid, {}, client=studio))
    # QC never passes a shot it could not look at: each one waits for a person.
    assert report["status"] == "needs_decision" and report["counts"]["unreviewed"] == 4
    assert {d["reason"] for d in report["decisions"]} == {"not reviewed"}
    monkeypatch.setenv(studio_qc.UNREVIEWED_ENV, "1")
    allowed = asyncio.run(studio_qc.run_qc(None, pid, {}, client=studio))
    assert allowed["status"] == "passed" and allowed["counts"]["unreviewed"] == 4
    monkeypatch.delenv(studio_qc.UNREVIEWED_ENV)

    async def cap_on_redo(*args, **kwargs):
        return {"status": "stopped_at_cap", "stop_reason": "cap", "shots_generated": 0}

    monkeypatch.setattr(llm, "_call_with_agent_system", _Studio({"s0": [_redo()]}).model)
    monkeypatch.setattr(studio_qc.studio_shoot, "run_shoot", cap_on_redo)
    capped = asyncio.run(studio_qc.run_qc(None, pid, {}, client=studio))
    assert capped["decisions"][-1]["reason"] == "stopped at the cap during redos"


# ---------------------------------------------------------------------------
# Routes and the benchmark
# ---------------------------------------------------------------------------


def _locked_api(client) -> str:
    pid = client.post("/internal/productions", json={"title": "Paper Boat", "brief": BRIEF}).json()[
        "production_id"
    ]
    sp.lock_production_brief(None, pid, cost_estimate_usd=10, cost_cap_usd=40)
    from test_studio_shoot import _plan

    storage_shots.replace_shot_plan(None, pid, _plan())
    return pid


def test_qc_and_produce_routes(client, db, storage, monkeypatch) -> None:
    studio = _Studio()
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "dry-run")
    monkeypatch.delenv(render_client.RENDER_URL_ENV, raising=False)
    pid = _locked_api(client)
    assert client.post(f"/internal/productions/{pid}/produce", json={}).status_code == 503
    monkeypatch.setattr(render_client, "default_client", lambda: studio)
    monkeypatch.setattr(gen, "registry_for", lambda vault: _registry(_Provider()))
    assert client.post(f"/internal/productions/{pid}/qc", json={}).status_code == 409
    assert client.post("/internal/productions/missing/qc", json={}).status_code == 404
    done = client.post(
        f"/internal/productions/{pid}/produce",
        json={"wait": True, "vault": {"gemini_api_key": "sk-secret-value"}},
    )
    assert done.status_code == 202 and done.json()["status"] == "in_review", done.text
    state = client.get(f"/internal/productions/{pid}/produce").json()
    assert (
        state["status"] == "in_review"
        and state["running"] is False
        and state["qc"]["status"] == "passed"
    )
    assert "sk-secret-value" not in str(sp.get_production(None, pid))
    assert client.post(f"/internal/productions/{pid}/produce", json={}).status_code == 409
    assert client.get("/internal/productions/missing/produce").status_code == 404
    back = client.post(
        f"/internal/productions/{pid}/review", json={"decision": "changes", "notes": "x"}
    )
    assert back.json()["status"] == "in_production"
    qc_run = client.post(f"/internal/productions/{pid}/qc", json={"wait": True})
    assert qc_run.status_code == 202 and qc_run.json()["status"] == "passed"
    started = client.post(f"/internal/productions/{pid}/qc", json={})
    assert started.json()["running"] is True


def test_start_errors_map_to_http(client, db, storage, monkeypatch) -> None:
    monkeypatch.setattr(render_client, "default_client", lambda: _Studio())
    monkeypatch.setattr(gen, "registry_for", lambda vault: _registry(_Provider()))
    pid = _locked_api(client)
    for exc, code in (
        (LookupError("gone"), 404),
        (sp.pr.ProductionError("no"), 409),
        (render_client.RenderUnavailable("down"), 503),
        (render_client.RenderFailed("bad"), 502),
    ):

        async def boom(*args, _exc=exc, **kwargs):
            raise _exc

        monkeypatch.setattr(studio_qc, "run_production", boom)
        assert (
            client.post(f"/internal/productions/{pid}/produce", json={"wait": True}).status_code
            == code
        )

    async def fails(*args, **kwargs):
        raise RuntimeError("worker crashed")

    monkeypatch.setattr(studio_qc, "run_production", fails)
    assert client.post(f"/internal/productions/{pid}/produce", json={}).json()["running"] is True


def test_benchmark_route_and_runs(client, db, monkeypatch) -> None:
    async def writer(**kwargs):
        if kwargs["agent_id"] == "STUDIO-03-HEAD-WRITER":
            return None, "gemini", "g", "r"  # fallback script
        return {"approved": True, "flags": []}, "gemini", "g", "r"

    monkeypatch.setattr(llm, "_call_with_agent_system", writer)
    first = client.post(
        "/internal/studio/benchmark",
        json={"label": "baseline", "keys": ["paper-boat", "lantern-ad"]},
    )
    assert first.status_code == 200, first.text
    run = first.json()
    assert [r["key"] for r in run["results"]] == ["paper-boat", "lantern-ad"]
    assert run["aggregate"]["briefs"] == 2 and run["comparison"]["previous_run_id"] is None
    assert all(r["source"] == "fallback" for r in run["results"])
    second = client.post("/internal/studio/benchmark", json={"keys": ["paper-boat"]}).json()
    assert second["comparison"]["previous_run_id"] == run["run_id"]
    assert second["comparison"]["briefs"]["paper-boat"] == 0
    listed = client.get("/internal/studio/benchmark?limit=5").json()["runs"]
    assert [r["run_id"] for r in listed] == [second["run_id"], run["run_id"]]
    assert listed[1]["label"] == "baseline" and listed[1]["aggregate"]["average"] is not None
    assert client.post("/internal/studio/benchmark", json={"keys": ["nope"]}).status_code == 404


def test_benchmark_survives_a_broken_brief(db, monkeypatch) -> None:
    async def broken(brief):
        raise RuntimeError("writer crashed")

    monkeypatch.setattr(studio_benchmark.studio_writing, "write_script", broken)
    run = asyncio.run(studio_benchmark.run_benchmark(None, keys=["neon-tide"]))
    assert run["results"][0]["score"] is None and "crashed" in run["results"][0]["error"]
    assert run["aggregate"]["average"] is None


def test_runs_see_the_callers_vault(client, db, storage, monkeypatch) -> None:
    """Build-out PR 9: QC, the production run and the benchmark make model calls
    with the console's vault keys, and the keys are gone once the call ends."""
    config = importlib.import_module("orchestrator.llm_delegation.config")
    seen: dict[str, dict[str, str]] = {}

    def recorder(name):
        async def run(*args, **kwargs):
            seen[name] = dict(config.current_vault_secrets.get() or {})
            return {"status": "passed"} if name != "bench" else {"run_id": "r1"}

        return run

    monkeypatch.setattr(studio_qc, "run_qc", recorder("qc"))
    monkeypatch.setattr(studio_qc, "run_production", recorder("produce"))
    monkeypatch.setattr(studio_benchmark, "run_benchmark", recorder("bench"))
    monkeypatch.setattr(render_client, "default_client", lambda: _Studio())
    pid = _locked_api(client)
    vault = {"gemini_api_key": "sk-secret-value"}
    sp.update_production(None, pid, status="in_production")
    assert (
        client.post(
            f"/internal/productions/{pid}/qc", json={"wait": True, "vault": vault}
        ).status_code
        == 202
    )
    assert (
        client.post(
            f"/internal/productions/{pid}/produce", json={"wait": True, "vault": vault}
        ).status_code
        == 202
    )
    assert client.post("/internal/studio/benchmark", json={"vault": vault}).status_code == 200
    assert seen == {"qc": vault, "produce": vault, "bench": vault}
    assert not (config.current_vault_secrets.get() or {})


def test_qc_compares_models_and_the_cut_uses_the_winner(db, storage, monkeypatch) -> None:
    from test_studio_shoot import _Grok, _two

    monkeypatch.setenv(studio_qc.studio_shoot.studio_takes.COMPARE_ENV, "all")
    monkeypatch.delenv(studio_qc.studio_shoot.studio_takes.ROUTES_ENV, raising=False)
    low = {"scores": {**GOOD, "visual_quality": 7}}
    # s0 (dialogue) leads on Gemini: both takes need a redo, the tie keeps Gemini, the redo passes.
    # s1 (a long shot) leads on Grok Imagine; Gemini's take scores higher and wins.
    studio = _Studio({"s0": [_redo(), _redo(), {"scores": GOOD}], "s1": [low, {"scores": GOOD}]})
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    pid = _locked(db)
    gemini, grok = _Provider(), _Grok()
    shot = asyncio.run(studio_qc.studio_shoot.run_shoot(None, pid, {}, registry=_two(gemini, grok)))
    assert shot["shots_compared"] == 4
    report = asyncio.run(
        studio_qc.run_qc(None, pid, {}, client=studio, registry=_two(gemini, grok))
    )
    assert report["status"] == "passed", report
    assert report["redos"] == {"s0": 1}
    assert studio.reviews["s0"] == 3 and studio.reviews["s1"] == 2
    by_shot = {c["shot_id"]: c for c in report["model_comparisons"]}
    assert by_shot["s1"]["winner_provider"] == "gemini" and by_shot["s1"]["shot_type"] == "long"
    assert len(by_shot["s1"]["entries"]) == 2
    assert by_shot["s0"]["winner_provider"] == "gemini" and by_shot["s0"]["winner_asset_id"] is None
    assert report["model_wins"]["gemini/test"]["long"] >= 1
    takes = storage_takes.list_takes(None, pid, "s0")
    assert [t["provider"] for t in takes] == ["gemini", "xai", "gemini"]  # the redo stays on Gemini
    plan = storage_shots.get_shot_plan(None, pid)
    chosen = storage_takes.selected_assets(None, pid, plan)
    s1_takes = storage_takes.list_takes(None, pid, "s1")
    assert chosen["s1"] == next(t["asset_id"] for t in s1_takes if t["provider"] == "gemini")
    assert "s0" not in chosen

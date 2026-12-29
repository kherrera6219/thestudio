"""From an idea to a delivered film, for free: every step of the studio in sample mode.

The routes, PostgreSQL, the render worker and FFmpeg are real. Only object storage (a dict)
and the models (sample mode's scripts and test patterns) are not. In CI a missing FFmpeg or
PostgreSQL fails these tests, because a skip would hide that nothing proves this path.
"""

from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest
from test_studio_productions import client, db, pg_dsn  # noqa: F401
from test_studio_render import storage  # noqa: F401

# Whole films with a real FFmpeg: the draft that is watched, and the film.
pytestmark = pytest.mark.timeout(300)

worker = importlib.import_module("render_worker.main")
render = importlib.import_module("orchestrator.studio_render")
render_client = importlib.import_module("orchestrator.render_client")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
spend = importlib.import_module("orchestrator.storage_spend")
media = importlib.import_module("orchestrator.studio.media_providers")
script = importlib.import_module("orchestrator.studio.sample_script")
delegation = importlib.import_module("orchestrator.llm_delegation")
sample_mode = importlib.import_module("orchestrator.sample_mode")

IDEA = "A small robot finds a lost kite and brings it home. 15 seconds, please."
KEYS = ("GEMINI_API_KEY", "XAI_API_KEY", "ELEVENLABS_API_KEY", "OPENAI_API_KEY")


@pytest.fixture(scope="module", autouse=True)
def _real_tools(request) -> None:
    missing = "" if shutil.which("ffmpeg") and shutil.which("ffprobe") else "FFmpeg is missing"
    try:
        request.getfixturevalue("pg_dsn")
    except pytest.skip.Exception as exc:
        missing = str(exc)
    if missing and os.getenv("CI", "").lower() in {"1", "true"}:
        pytest.fail(f"CI has to prove the path from idea to master: {missing}")
    if missing:
        pytest.skip(missing)


class Studio:
    """The studio as its user sees it: one production and the routes that move it on."""

    def __init__(self, api: Any, files: dict[str, bytes]) -> None:
        self.api = api
        self.files = files
        self.pid = ""
        self.worker_up = True

    def post(self, step: str, code: int = 200, **body: Any) -> Any:
        answer = self.api.post(f"/internal/productions/{self.pid}/{step}", json=body)
        assert answer.status_code == code, f"{step}: {answer.status_code} {answer.text[:2000]}"
        return answer.json()

    def get(self, what: str = "") -> Any:
        answer = self.api.get(f"/internal/productions/{self.pid}{'/' if what else ''}{what}")
        assert answer.status_code == 200, answer.text
        return answer.json()

    def create(self, title: str = "The Kite") -> dict[str, Any]:
        made = self.api.post("/internal/productions", json={"title": title})
        assert made.status_code == 201, made.text
        self.pid = made.json()["production_id"]
        return made.json()

    def write(self, idea: str = IDEA, cap: float = 0) -> dict[str, Any]:
        """The idea through the Producer, Legal, the lock and the writers."""
        self.create()
        turn = self.post("producer", message=idea)
        assert turn["source"] == "model" and not turn["brief_issues"] and not turn["questions"]
        assert turn["brief"]["logline"].startswith("A small robot")
        assert turn["estimate"]["total_usd"] == 0
        assert self.post("rights-review")["clear"]
        self.post("lock-brief", cost_cap_usd=cap)
        written = self.post("script")
        assert written["status"] == "ready" and written["source"] == "model"
        return written

    def shot_ids(self) -> list[str]:
        return [shot["id"] for scene in self.get()["scenes"] for shot in scene["shots"]]

    def film(self) -> dict[str, Any]:
        return self.post("produce", 202, wait=True)


@pytest.fixture
def studio(client, db, storage, monkeypatch) -> Studio:
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "sample")
    monkeypatch.setenv("RENDER_SAMPLE_CLIPS", "1")
    monkeypatch.setenv("RENDER_WORKER_API_KEY", "worker-key")
    monkeypatch.setenv("RENDER_THREADS", "4")
    for name in (*KEYS, "STUDIO_ALLOW_SAMPLE_APPROVAL", "STUDIO_MONTHLY_CAP_USD", "LLM_PROVIDER"):
        monkeypatch.delenv(name, raising=False)

    async def no_network(*_args, **_kwargs):
        raise AssertionError("sample mode called a model")

    monkeypatch.setattr(delegation, "_post_with_retry", no_network)
    here = Studio(client, storage)

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    def client_of_the_worker():
        transport = (
            httpx.ASGITransport(app=worker.app) if here.worker_up else httpx.MockTransport(refuse)
        )
        return render_client.HttpRenderClient(
            "http://render", api_key="worker-key", transport=transport
        )

    monkeypatch.setattr(render_client, "default_client", client_of_the_worker)
    return here


def _probe(path: Path) -> dict[str, Any]:
    out = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_streams",
            "-show_format",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(out.stdout)


def _check_master(studio: Studio, master: dict[str, Any], seconds: float, tmp_path: Path) -> None:
    """The file itself, measured here and not read from the studio's own report."""
    content = studio.api.get(
        f"/internal/productions/{studio.pid}/assets/{master['asset_id']}/content"
    )
    assert content.status_code == 200
    path = tmp_path / "master.mp4"
    path.write_bytes(content.content)
    probe = _probe(path)
    kinds = sorted(stream["codec_type"] for stream in probe["streams"])
    assert kinds == ["audio", "video"]
    picture = next(s for s in probe["streams"] if s["codec_type"] == "video")
    assert (picture["codec_name"], picture["width"], picture["height"]) == ("h264", 1080, 1920)
    for stream in probe["streams"]:
        assert float(stream["duration"]) == pytest.approx(seconds, abs=0.2)
    tags = probe["format"]["tags"]
    assert tags["ai_generated"] == "true" and tags["sample"] == "true"
    record = master["metadata"]
    assert record["technical_issues"] == [] and record["captions_burned"]
    assert render.provenance.check_master(master) == []
    assert tags["provenance_sha256"] == record["provenance"]["embedded_tags"]["provenance_sha256"]


def _no_spend(studio: Studio) -> None:
    production = studio.get()
    assert production["cost_actual_usd"] == 0 and production["cost_estimate_usd"] == 0
    with studio.connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT COALESCE(SUM(amount_usd), 0), COALESCE(SUM(actual_usd), 0), "
            "COUNT(*) FILTER (WHERE status = 'reserved') FROM studio_spend_reservations"
        )
        assert [float(n) for n in cur.fetchone()] == [0, 0, 0]


# Several full renders: about 60 s alone, and longer beside other tests.
def test_an_idea_becomes_a_delivered_film(studio, db, monkeypatch, tmp_path) -> None:
    studio.connect = db
    written = studio.write()
    assert written["estimate"]["total_usd"] == 0 and written["cost_hold"] is None
    shots = studio.shot_ids()
    assert len(shots) == 3
    assert studio.get()["metadata"]["sample"] is True

    run = studio.film()
    assert run["status"] == "in_review", run
    assert run["shoot"]["shots_generated"] == 3 and run["shoot"]["references_made"] == 2
    assert run["qc"]["counts"]["pass"] == 3 and run["qc"]["redos"] == {}
    assert run["narration"]["lines_made"] == 1 and run["sound"]["effects_made"] == 6
    assert run["sound"]["effects_timed"] == run["sound"]["shots_watched"] == 3
    assert run["sound"]["score"] == "made" and run["final_review"]["status"] == "reviewed"

    assets = studio.get("assets")["assets"]
    assert all(a["uri"].startswith("s3://") for a in assets)
    assert {a["provider"] for a in assets if a["provider"]} == {"sample", "render-worker"}
    assert {a["kind"] for a in assets} == {
        *("image", "video", "voice", "music", "sfx", "caption", "master"),
    }
    first = studio.get("masters")["masters"]
    assert len(first) == 1
    _check_master(studio, first[0], 15.0, tmp_path)
    captions = next(a for a in assets if a["kind"] == "caption")
    srt = studio.files[captions["uri"].split("/", 3)[3]].decode()
    assert "This is a sample film." in srt and "-->" in srt

    # A note sends the cut back; the plan is free, changes one shot, and makes a new cut.
    studio.post("review", decision="changes", notes=f"{shots[1]}: make the kite red")
    plan = studio.post("changes")["plan"]
    assert plan["total_usd"] == 0 and plan["read_by"] == "sample/scripted"
    assert [(i["kind"], i["shot_id"]) for i in plan["items"]] == [("film", shots[1])]
    assert plan["not_done"] == []
    again = studio.post("apply-changes", 202, plan_id=plan["id"], wait=True)
    assert again["status"] == "in_review" and again["shoot"]["shots_generated"] == 1
    changed = studio.get()["scenes"][0]["shots"][1]
    assert "make the kite red" in changed["description"]
    masters = studio.get("masters")["masters"]
    assert len(masters) == 2 and masters[0]["content_digest"] != first[0]["content_digest"]
    _check_master(studio, masters[0], 15.0, tmp_path)

    # Approval is refused, and only the test flag lets it through.
    refused = studio.post("review", 409, decision="approve")
    assert "sample film" in refused["detail"]
    assert studio.get()["status"] == "in_review"
    monkeypatch.setenv("STUDIO_ALLOW_SAMPLE_APPROVAL", "1")
    assert studio.post("review", decision="approve")["status"] == "delivered"
    assert studio.get()["status"] == "delivered"
    _no_spend(studio)


def test_a_failed_shot_is_filmed_again(studio, monkeypatch) -> None:
    studio.write()
    reviewed: list[str] = []
    passing = script.SCRIPTS["studio creative qc"][1]

    def strict_once(prompt: str) -> dict[str, Any]:
        reviewed.append(prompt)
        if len(reviewed) > 1:
            return passing(prompt)
        scores = {"brief_match": 3, "continuity": 8, "visual_quality": 8, "safety": 10}
        return {"scores": scores, "issues": ["no kite"], "fix": "show the kite", "verdict": "redo"}

    monkeypatch.setitem(
        script.SCRIPTS, "studio creative qc", ("STUDIO-36-CREATIVE-QC", strict_once)
    )
    assert studio.post("shoot", 202, wait=True)["status"] == "complete"
    report = studio.post("qc", 202, wait=True)
    assert report["status"] == "passed"
    # The shots are reviewed at once, so any of them can be the one that fails.
    [(first, redos)] = report["redos"].items()
    assert redos == 1 and first in studio.shot_ids()
    assert len(reviewed) == 4  # three shots, then the failed one again
    takes = studio.get(f"shots/{first}/takes")["takes"]
    assert len(takes) == 2
    newest = max(takes, key=lambda t: t["take_number"])
    assert "Fix from review: show the kite" in newest["prompt"]
    clips = [a for a in studio.get("assets?kind=video")["assets"] if a["shot_id"] == first]
    assert len({clip["content_digest"] for clip in clips}) == 2


def test_the_rights_check_refuses_a_brief(studio) -> None:
    studio.create()
    studio.post("producer", message="Famous Person visits a harbor. 15 seconds.")
    review = studio.post("rights-review")
    assert not review["clear"] and review["flags"][0]["name"] == "Famous Person"
    refused = studio.post("lock-brief", 409, cost_cap_usd=5)
    assert refused["detail"]["rights_issues"] == ["real person: Famous Person"]
    assert studio.get()["status"] == "draft"
    studio.post("script", 409)
    studio.post("produce", 409, wait=True)
    assert studio.get("assets")["assets"] == []


def test_the_monthly_cap_stops_the_shoot(studio, monkeypatch) -> None:
    """Sample clips are free, so this one test puts a price on them."""

    def priced(_self, request) -> float:
        return 1.0 if request.kind is media.MediaKind.VIDEO else 0.0

    studio.write(cap=50)
    monkeypatch.setattr(media.SampleProvider, "estimate_cost", priced)
    monkeypatch.setenv("STUDIO_MONTHLY_CAP_USD", "2")
    run = studio.film()
    assert run["status"] == "shoot_stopped_at_cap"
    assert "monthly cap" in run["shoot"]["stop_reason"]
    assert run["shoot"]["shots_generated"] == 2
    assert studio.get()["cost_actual_usd"] == 2.0
    # With room again, the run films only the shot that is missing.
    monkeypatch.setenv("STUDIO_MONTHLY_CAP_USD", "10")
    assert studio.post("shoot", 202, wait=True)["shots_generated"] == 1
    assert studio.get()["cost_actual_usd"] == 3.0


def test_a_render_worker_that_is_down_is_named_and_a_retry_works(studio, tmp_path) -> None:
    studio.write()
    studio.worker_up = False
    run = studio.film()
    assert run["status"] == "shoot_partial" and run["shoot"]["shots_generated"] == 0
    failures = studio.get("shoot")["failures"]
    assert "render worker unreachable" in failures[0]["error"]
    studio.worker_up = True
    assert studio.post("shoot", 202, wait=True)["shots_generated"] == 3
    studio.worker_up = False
    refused = studio.post("render", 503, wait=True)
    assert "render worker unreachable" in refused["detail"]
    assert studio.get()["status"] == "in_production"
    studio.worker_up = True
    assert studio.post("render", 202, wait=True)["status"] == "in_review"
    _check_master(studio, studio.get("masters")["masters"][0], 15.0, tmp_path)


STEPS = (
    ("producer", {"message": "hello"}),
    ("rights-review", {}),
    ("script", {}),
    ("generate", {"kind": "image", "prompt": "a kite"}),
    ("storyboard/generate", {}),
    ("shoot", {}),
    ("qc", {}),
    ("produce", {}),
    ("changes", {}),
    ("apply-changes", {"plan_id": "p"}),
)


def test_sample_and_real_work_never_mix(studio, monkeypatch) -> None:
    studio.write()
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "gemini")
    for step, body in STEPS:
        refused = studio.post(step, 409, vault={"gemini_api_key": "k"}, **body)
        assert "this is a sample film" in refused["detail"], step
    # The storage refuses too, for work that does not come through these routes.
    with pytest.raises(sample_mode.MixedModes):
        spend.reserve(None, studio.pid, 0.0)
    with pytest.raises(sample_mode.MixedModes):
        spend.reserve_text(None, studio.pid, 0.0, purpose="test")
    real_file = {"kind": "video", "uri": "s3://studio/a.mp4", "provider": "gemini"}
    assert "sample film cannot use" in studio.post("assets", 409, **real_file)["detail"]

    real = studio.create("A real film")
    assert "sample" not in real["metadata"]
    sample_file = {**real_file, "provider": "sample"}
    assert "cannot be used in a real" in studio.post("assets", 409, **sample_file)["detail"]
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "sample")
    for step, body in STEPS:
        refused = studio.post(step, 409, **body)
        assert "not started as a sample film" in refused["detail"], step
    # The mark is the studio's own: a caller can neither set nor remove it.
    for wanted in (True, False):
        path = f"/internal/productions/{studio.pid}"
        assert studio.api.patch(path, json={"metadata": {"sample": wanted}}).status_code == 409


def test_sample_references_stay_out_of_a_real_series(studio, monkeypatch) -> None:
    series = {"series": "Harbor", "logline": "x"}
    looks = {"direction": {"style_guide": {"palette": "blue"}}}
    sample = sp.create_production(None, title="One", brief=series, metadata={"sample": True})
    sp.update_production(None, sample["production_id"], metadata=looks)
    storage_assets.record_asset(
        None,
        sample["production_id"],
        kind="image",
        uri="s3://studio/pip.png",
        role="character_ref",
        provider="sample",
        metadata={"subject": "character:pip"},
    )
    real = sp.create_production(None, title="Two", brief=series)["production_id"]
    twin = sp.create_production(None, title="Three", brief=series, metadata={"sample": True})
    for pid, found in ((real, 0), (twin["production_id"], 1)):
        refs = storage_assets.list_reference_assets(
            None, series="Harbor", exclude_production_id=pid
        )
        assert len(refs) == found
        assert bool(storage_assets.series_style_guide(None, "Harbor", pid)) is bool(found)

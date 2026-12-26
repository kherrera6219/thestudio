"""Staged render jobs: long films travel one file at a time, and the master comes back as a file."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import importlib
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "render-worker"))
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

worker = importlib.import_module("render_worker.main")
tools = importlib.import_module("render_worker.tools")
render = importlib.import_module("orchestrator.studio_render")
studio_media = importlib.import_module("orchestrator.studio_media")
render_client = importlib.import_module("orchestrator.render_client")
object_store = importlib.import_module("orchestrator.object_store")
studio_storage = importlib.import_module("orchestrator.studio_storage")

from test_studio_render import media, needs_ffmpeg  # noqa: F401


@pytest.fixture
def jobs(tmp_path, monkeypatch):
    monkeypatch.setenv("RENDER_JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.delenv("RENDER_WORKER_API_KEY", raising=False)
    return TestClient(worker.app)


def test_job_lifecycle_and_limits(jobs, monkeypatch) -> None:
    opened = jobs.post("/jobs")
    assert opened.status_code == 201 and opened.json()["max_job_bytes"] == 40_000_000_000
    job = opened.json()["job_id"]
    assert jobs.put(f"/jobs/{job}/inputs/a.mp4", content=b"abc").json() == {
        "name": "a.mp4",
        "bytes": 3,
    }
    assert jobs.put(f"/jobs/{job}/inputs/a.mp4", content=b"abcd").json()["bytes"] == 4  # replaced
    assert jobs.put(f"/jobs/{job}/inputs/..%2Fx", content=b"a").status_code in (404, 422)
    assert jobs.put(f"/jobs/{job}/inputs/bad name", content=b"a").status_code == 422
    assert jobs.put(f"/jobs/{job}/inputs/e.mp4", content=b"").status_code == 422
    monkeypatch.setenv("RENDER_MAX_INPUT_BYTES", "5")
    assert jobs.put(f"/jobs/{job}/inputs/b.mp4", content=b"123456").status_code == 413
    monkeypatch.setenv("RENDER_MAX_INPUT_BYTES", "100")
    monkeypatch.setenv("RENDER_MAX_JOB_BYTES", "6")
    assert jobs.put(f"/jobs/{job}/inputs/c.mp4", content=b"123").status_code == 413
    staged = sorted(p.name for p in (worker.jobs_root() / job / "in").iterdir())
    assert staged == ["a.mp4"]  # no partial files are left behind
    assert jobs.get(f"/jobs/{job}/master").status_code == 404
    assert jobs.get("/jobs/nothex/master").status_code == 404
    assert jobs.post(f"/jobs/{'0' * 32}/render", json={"spec": {}}).status_code == 404
    assert jobs.delete(f"/jobs/{job}").json() == {"job_id": job, "deleted": True}
    assert jobs.delete(f"/jobs/{job}").status_code == 404


def test_jobs_need_the_key_and_tools(jobs, monkeypatch) -> None:
    monkeypatch.setenv("RENDER_WORKER_API_KEY", "k" * 32)
    assert jobs.post("/jobs").status_code == 401
    job = jobs.post("/jobs", headers={"x-api-key": "k" * 32}).json()["job_id"]
    monkeypatch.setattr(tools, "installed", lambda: {"ffmpeg": None, "ffprobe": None})
    assert (
        jobs.post(
            f"/jobs/{job}/render", json={"spec": {}}, headers={"x-api-key": "k" * 32}
        ).status_code
        == 503
    )


def test_old_jobs_are_swept(jobs) -> None:
    job = jobs.post("/jobs").json()["job_id"]
    stale = worker.jobs_root() / job
    old = time.time() - 7 * 3600
    os.utime(stale, (old, old))
    (worker.jobs_root() / "not-a-job").mkdir()
    assert worker._sweep_jobs() == 1 and not stale.exists()
    assert (worker.jobs_root() / "not-a-job").exists()


@needs_ffmpeg
def test_staged_render_through_the_client(jobs, media, tmp_path) -> None:
    client = render_client.HttpRenderClient(
        "http://render", transport=httpx.ASGITransport(app=worker.app)
    )
    spec = {
        "width": 540,
        "height": 960,
        "fps": 30,
        "clips": [{"name": "talk.mp4", "duration_s": 2}, {"name": "silent.mp4", "duration_s": 1.5}],
        "music": {"name": "score.wav"},
    }
    store = {
        "s3://b/talk.mp4": media["talk.mp4"],
        "s3://b/silent.mp4": media["silent.mp4"],
        "s3://b/score.wav": media["score.wav"],
    }
    out = tmp_path / "master.mp4"
    result = asyncio.run(
        client.render_staged(
            spec, {Path(uri).name: uri for uri in store}, store.__getitem__, str(out)
        )
    )
    body = out.read_bytes()
    assert body[4:8] == b"ftyp" and result["sha256"] == hashlib.sha256(body).hexdigest()
    assert result["measurements"]["duration_s"] == pytest.approx(3.5, abs=0.1)
    assert list(worker.jobs_root().iterdir()) == []  # the job was removed
    with pytest.raises(render_client.RenderFailed, match="missing inputs"):
        asyncio.run(
            client.render_staged(spec, {"talk.mp4": "s3://b/talk.mp4"}, store.__getitem__, str(out))
        )
    assert list(worker.jobs_root().iterdir()) == []


def test_staged_client_errors(tmp_path) -> None:
    state = {"master": b"abc", "sha": "nope", "fail": ""}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if state["fail"] and path.endswith(state["fail"]):
            return httpx.Response(500, json={"detail": "broken"})
        if path == "/jobs":
            return httpx.Response(201, json={"job_id": "j"})
        if path.endswith("/render"):
            return httpx.Response(200, json={"sha256": state["sha"]})
        if path.endswith("/master"):
            return httpx.Response(200, content=state["master"])
        return httpx.Response(200, json={})

    client = render_client.HttpRenderClient("http://r", transport=httpx.MockTransport(handler))
    out = str(tmp_path / "m.mp4")
    with pytest.raises(render_client.RenderFailed, match="does not match"):
        asyncio.run(client.render_staged({}, {"a.mp4": "u"}, lambda uri: b"x", out))
    state["sha"] = hashlib.sha256(b"abc").hexdigest()
    assert asyncio.run(client.render_staged({}, {}, lambda uri: b"x", out))["sha256"]
    state["fail"] = "/master"
    with pytest.raises(render_client.RenderFailed, match="500: broken"):
        asyncio.run(client.render_staged({}, {}, lambda uri: b"x", out))

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    offline = render_client.HttpRenderClient("http://r", transport=httpx.MockTransport(down))
    with pytest.raises(render_client.RenderUnavailable):
        asyncio.run(offline.render_staged({}, {}, lambda uri: b"x", out))


def test_large_masters_upload_from_disk(tmp_path, monkeypatch) -> None:
    path = tmp_path / "big.mp4"
    path.write_bytes(b"m" * 100)
    uploads = []

    def put_file(settings, key, filename, content_type, metadata):
        uploads.append((key, filename, content_type))
        return {"bucket": "studio", "key": key}

    monkeypatch.setattr(object_store, "put_file", put_file)
    monkeypatch.setattr(studio_media, "_INLINE_PUT_BYTES", 10)
    stored = studio_media.put_file(None, "p1", "master", str(path), "video/mp4", "mp4")
    assert stored["bytes"] == 100 and stored["uri"].startswith("s3://studio/productions/p1/master/")
    assert stored["digest"] == "sha256:" + hashlib.sha256(b"m" * 100).hexdigest()
    assert uploads[0][1] == str(path)
    monkeypatch.setenv(studio_storage.POLICY_ENV, '{"limits_mb": {"master": 0.00001}}')
    with pytest.raises(render_client.RenderFailed, match="limit"):
        studio_media.put_file(None, "p1", "master", str(path), "video/mp4", "mp4")


def test_object_store_put_file(tmp_path, monkeypatch) -> None:
    calls = []

    class _S3:
        def upload_file(self, filename, bucket, key, ExtraArgs):
            calls.append((filename, bucket, key, ExtraArgs))

    settings = SimpleNamespace(object_storage_bucket="studio")
    monkeypatch.setattr(object_store, "ensure_bucket", lambda s: None)
    monkeypatch.setattr(object_store, "_s3_client", lambda s: _S3())
    monkeypatch.setattr(object_store, "_object_url", lambda s, key: f"u/{key}")
    stored = object_store.put_file(
        settings, "k", "/tmp/f", content_type="video/mp4", metadata={"production": "p"}
    )
    assert stored == {"bucket": "studio", "key": "k", "etag": "", "url": "u/k"}
    assert calls[0][3] == {"ContentType": "video/mp4", "Metadata": {"production": "p"}}


def test_a_tool_that_runs_out_of_time_says_so(jobs, monkeypatch) -> None:
    def slow(argv, *, timeout_s, max_file_bytes, cwd):
        raise subprocess.TimeoutExpired(argv, timeout_s)

    monkeypatch.setattr(
        tools, "installed", lambda: {"ffmpeg": "/bin/ffmpeg", "ffprobe": "/bin/ffp"}
    )
    monkeypatch.setattr(tools, "run_tool", slow)
    clip = base64.b64encode(b"clip").decode()
    answer = jobs.post("/keyframes", json={"name": "a.mp4", "data": clip, "count": 3})
    assert answer.status_code == 504
    assert answer.json()["detail"] == "reading the media timed out after 60 seconds"

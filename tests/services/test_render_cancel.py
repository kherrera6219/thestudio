"""One render at a time, and one that nobody wants any more ends at once, FFmpeg included."""

from __future__ import annotations

import asyncio
import importlib
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]

worker = importlib.import_module("render_worker.main")
work = importlib.import_module("render_worker.work")
render = importlib.import_module("orchestrator.studio_render")
render_client = importlib.import_module("orchestrator.render_client")

KEY = {"x-api-key": "worker-key"}
SEED = "ab" * 32
SPEC = {"spec": {"clips": []}}
# In place of FFmpeg: a tool with a child of its own that ignores a polite request to end.
SLOW_TOOL = """#!/bin/sh
trap '' TERM
echo $$ >> "$HOME/pids"
sleep 300 &
echo $! >> "$HOME/pids"
wait
"""


def _alive(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def _until(true, seconds: float = 10) -> float:
    started = time.monotonic()
    while not true():
        assert time.monotonic() - started < seconds
        time.sleep(0.02)
    return time.monotonic() - started


@pytest.fixture
def slow_tool(tmp_path) -> Path:
    folder = tmp_path / "bin"
    folder.mkdir()
    for name in ("ffmpeg", "ffprobe"):
        (folder / name).write_text(SLOW_TOOL)
        (folder / name).chmod(0o755)
    return folder


class Worker:
    """The real worker under uvicorn, as in its container."""

    def __init__(self, folder: Path, tools: Path) -> None:
        self.jobs = folder / "jobs"
        self.tmp = folder / "tmp"
        self.tmp.mkdir()
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        self.log = (folder / "worker.log").open("wb")
        self.process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "render_worker.main:app", "--port", str(port)],
            cwd=ROOT / "services" / "render-worker",
            env={
                "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
                "PYTHONPATH": str(ROOT),
                "TMPDIR": str(self.tmp),
                "RENDER_JOBS_DIR": str(self.jobs),
                "RENDER_WORKER_API_KEY": KEY["x-api-key"],
                "RENDER_SAMPLE_CLIPS": "1",
                "RENDER_QUEUE": "1",
            },
            stdout=self.log,
            stderr=self.log,
        )
        self.api = httpx.Client(base_url=self.url, headers=KEY, timeout=30)
        _until(self.answers, 30)

    def answers(self) -> bool:
        try:
            return self.api.get("/healthz").status_code == 200
        except httpx.HTTPError:
            return False

    def job(self) -> str:
        job = self.api.post("/jobs").json()["job_id"]
        assert self.api.put(f"/jobs/{job}/inputs/a.mp4", content=b"x").status_code == 200
        return job

    def pids(self, job: str) -> list[int]:
        """The tool of a job and that tool's child, once both run."""
        path = self.jobs / job / "pids"
        found = [int(p) for p in path.read_text().split()] if path.exists() else []
        return found if len(found) == 2 else []

    def render(self, job: str) -> tuple[threading.Thread, list[httpx.Response]]:
        answers: list[httpx.Response] = []

        def ask() -> None:
            answers.append(self.api.post(f"/jobs/{job}/render", json=SPEC))

        thread = threading.Thread(target=ask)
        thread.start()
        return thread, answers


@pytest.fixture
def live(tmp_path, slow_tool):
    running = Worker(tmp_path, slow_tool)
    yield running
    running.api.close()
    running.process.send_signal(signal.SIGKILL)
    running.process.wait(10)
    running.log.close()


def test_a_deleted_job_ends_its_render_and_the_next_one_starts(live) -> None:
    first, second, third = live.job(), live.job(), live.job()
    one, answer_one = live.render(first)
    _until(lambda: live.pids(first))
    pids = live.pids(first)
    two, answer_two = live.render(second)
    time.sleep(0.3)
    assert not live.pids(second)  # it waits for its turn
    again = live.api.post(f"/jobs/{first}/render", json=SPEC)
    assert again.status_code == 409 and "already being rendered" in again.text
    busy = live.api.post(f"/jobs/{third}/render", json=SPEC)
    assert busy.status_code == 503 and busy.headers["retry-after"] == "5"
    # Clips and probes do not wait for a render.
    with pytest.raises(httpx.ReadTimeout):
        live.api.post("/sample-clip", json={"seed": SEED, "duration_s": 1}, timeout=1)
    assert httpx.delete(f"{live.url}/jobs/{first}").status_code == 401
    assert all(_alive(pid) for pid in pids)

    pressed = time.monotonic()
    assert live.api.delete(f"/jobs/{first}").json()["deleted"] is True
    assert time.monotonic() - pressed < 5
    assert not any(_alive(pid) for pid in pids) and not (live.jobs / first).exists()
    one.join(5)
    assert answer_one[0].status_code == 409 and "cancelled" in answer_one[0].text
    _until(lambda: live.pids(second))  # the next in line
    live.api.delete(f"/jobs/{second}")
    two.join(5)
    assert answer_two[0].status_code == 409
    assert list(live.jobs.iterdir()) == [live.jobs / third]


def test_a_caller_that_goes_away_ends_the_render(live) -> None:
    job, waiting = live.job(), live.job()
    with httpx.Client(headers=KEY) as caller:
        for name in (job, waiting):
            with pytest.raises(httpx.ReadTimeout):
                # A busy machine needs more than half a second until FFmpeg runs.
                patience = 2 if name == job else 0.5
                caller.post(f"{live.url}/jobs/{name}/render", json=SPEC, timeout=patience)
            if name == job:
                pids = live.pids(job)
                assert pids
    assert _until(lambda: not any(_alive(pid) for pid in pids), 5) < 5
    _until(lambda: not list(live.jobs.iterdir()), 5)
    # The same for the work that takes no turn.
    with pytest.raises(httpx.ReadTimeout):
        live.api.post("/sample-clip", json={"seed": SEED, "duration_s": 1}, timeout=0.5)
    _until(lambda: not list(live.tmp.glob("sample-*")), 5)


def test_a_cancelled_client_cancels_the_render(live, tmp_path) -> None:
    """What a stop and a shutdown of the orchestrator do."""

    async def test() -> list[int]:
        client = render_client.HttpRenderClient(live.url, api_key=KEY["x-api-key"])
        task = asyncio.create_task(
            client.render_staged(
                SPEC["spec"], {"a.mp4": "s3://b/a"}, lambda _uri: b"x", str(tmp_path / "m.mp4")
            )
        )
        while True:
            assert not task.done()
            jobs = list(live.jobs.iterdir()) if live.jobs.exists() else []
            if jobs and (pids := live.pids(jobs[0].name)):
                break
            await asyncio.sleep(0.02)
        cancelled = time.monotonic()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert time.monotonic() - cancelled < 5
        return pids

    pids = asyncio.run(test())
    assert not any(_alive(pid) for pid in pids)
    assert list(live.jobs.iterdir()) == []


def test_a_film_asks_again_until_it_is_its_turn(monkeypatch) -> None:
    answers = [
        httpx.Response(503, headers={"Retry-After": "5"}, json={"detail": "another render"}),
        httpx.Response(200, json={"ok": True}),
    ]
    slept: list[float] = []

    async def ask() -> httpx.Response:
        return answers.pop(0)

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(render.asyncio, "sleep", sleep)
    assert asyncio.run(render_client._in_turn(ask)) == {"ok": True} and slept == [5.0]
    monkeypatch.setattr(render_client, "MAX_TURN_WAIT_S", 1.0)
    answers.append(httpx.Response(503, headers={"Retry-After": "5"}, json={"detail": "busy"}))
    with pytest.raises(render_client.RenderFailed, match="503: busy"):
        asyncio.run(render_client._in_turn(ask))


def _tool(argv: list[str], timeout_s: float, tmp_path: Path) -> Any:
    return work.run(
        argv, timeout_s=timeout_s, cwd=str(tmp_path), env={"HOME": str(tmp_path)}, preexec_fn=int
    )


def test_a_tool_that_takes_too_long_dies_with_its_children(tmp_path, slow_tool) -> None:
    assert _tool(["/bin/echo", "done"], 5, tmp_path).stdout == "done\n"
    with pytest.raises(subprocess.TimeoutExpired):
        _tool([str(slow_tool / "ffmpeg")], 0.5, tmp_path)
    pids = [int(p) for p in (tmp_path / "pids").read_text().split()]
    assert len(pids) == 2
    _until(lambda: not any(_alive(pid) for pid in pids), 2)
    # A render's steps share its time: this one has none left for the second.
    with work.Work().running(0.2):
        assert _tool(["/bin/sleep", "0.05"], 5, tmp_path).returncode == 0
        with pytest.raises(subprocess.TimeoutExpired):
            _tool(["/bin/sleep", "5"], 5, tmp_path)


def test_renders_take_turns_in_order(monkeypatch) -> None:
    queue = work.Queue()
    running, order = work.Work(), []
    ready = threading.Event()
    end = threading.Event()

    def hold() -> None:
        with queue.turn(running, 2):
            ready.set()
            end.wait(10)

    def wait(name: str, job: Any) -> None:
        try:
            with queue.turn(job, 2):
                order.append(name)
        except work.Cancelled:
            order.append(f"{name} cancelled")

    threads = [threading.Thread(target=hold)]
    threads[0].start()
    ready.wait(5)
    jobs = {name: work.Work() for name in ("a", "b")}
    for name, job in jobs.items():
        threads.append(threading.Thread(target=wait, args=(name, job)))
        threads[-1].start()
        _until(lambda job=job: job in queue._line)
    with pytest.raises(work.QueueFull):
        with queue.turn(work.Work(), 2):
            pass
    jobs["a"].cancel()
    _until(lambda: order == ["a cancelled"])
    end.set()
    for thread in threads:
        thread.join(5)
    assert order == ["a cancelled", "b"] and queue._line == []
    # Nobody waits for ever: the caller is told to ask again.
    monkeypatch.setattr(work, "TURN_S", 0.05)
    with queue.turn(running, 2), pytest.raises(work.QueueFull):
        with queue.turn(work.Work(), 2):
            pass
    # Cancelled before it began.
    late = work.Work()
    late.cancel()
    with pytest.raises(work.Cancelled), late.running():
        pass

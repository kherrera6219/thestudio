"""Stop: nothing new is bought, what was sent is kept, and carrying on makes only the rest."""

from __future__ import annotations

import asyncio
import functools
import importlib
import subprocess
import threading
import time
from contextvars import ContextVar
from typing import Any

import httpx
import pytest
from test_durable_jobs import _until, _with_keeper, _work, quick  # noqa: F401
from test_idea_to_master import studio  # noqa: F401
from test_studio_productions import client, db, pg_dsn  # noqa: F401
from test_studio_render import storage  # noqa: F401
from test_studio_shoot import _locked, _Provider, _registry

from shared_runtime.audit_identity import Actor

fence = importlib.import_module("orchestrator.job_fence")
stop = importlib.import_module("orchestrator.job_stop")
job_keeper = importlib.import_module("orchestrator.job_keeper")
backlog = importlib.import_module("orchestrator.storage_backlog")
jobs = importlib.import_module("orchestrator.storage_jobs")
storage_job_views = importlib.import_module("orchestrator.storage_job_views")
llm = importlib.import_module("orchestrator.llm_delegation")
main = importlib.import_module("orchestrator.main")
media = importlib.import_module("orchestrator.studio.media_providers")
engine = importlib.import_module("orchestrator.studio_shoot")
script = importlib.import_module("orchestrator.studio.sample_script")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
storage_audit = importlib.import_module("orchestrator.storage_audit")
spend = importlib.import_module("orchestrator.storage_spend")
takes = importlib.import_module("orchestrator.studio_takes")
transport = importlib.import_module("orchestrator.llm_delegation.transport")
worker = importlib.import_module("render_worker.main")

KIND = media.MediaKind


class Provider:
    """Sample mode's provider with a price and a bill. A test can hold its answers back."""

    def __init__(self, monkeypatch) -> None:
        self.bill: list[tuple[str, str]] = []  # every order: its kind and its prompt
        self.hold_kind: Any = None
        self.reached = asyncio.Event()
        self.go_on = asyncio.Event()
        make, send = media.SampleProvider.generate, media.order_sending
        ordered: ContextVar[tuple[str, str]] = ContextVar("ordered")

        async def order_sending(name):
            await send(name)
            self.bill.append(ordered.get())

        async def generate(inner, request):
            ordered.set((request.kind.value, request.prompt))
            result = await make(inner, request)  # sent, and its answer takes a while
            await self.pass_by(request.kind)
            return result

        monkeypatch.setattr(media, "order_sending", order_sending)
        monkeypatch.setattr(media.SampleProvider, "generate", generate)
        monkeypatch.setattr(media.SampleProvider, "estimate_cost", lambda _self, _request: 1.0)
        # Its reading and writing, which is free but is stopped the same way.
        answer = llm._call_with_agent_system

        async def call(**kwargs):
            await self.pass_by(kwargs["call_context"])
            return await answer(**kwargs)

        monkeypatch.setattr(llm, "_call_with_agent_system", call)

    def hold(self, kind: Any) -> None:
        self.hold_kind = kind
        self.reached, self.go_on = asyncio.Event(), asyncio.Event()

    async def pass_by(self, what: Any) -> None:
        if self.hold_kind is not None and what == self.hold_kind:
            self.reached.set()
            await self.go_on.wait()


class Desk:
    """The user's side, on one event loop with the run, so both really happen at once."""

    def __init__(self, api: httpx.AsyncClient, pid: str) -> None:
        self.api = api
        self.pid = pid

    async def ask(self, method: str, step: str = "", code: int = 200, **body: Any) -> Any:
        path = f"/internal/productions/{self.pid}{'/' if step else ''}{step}"
        answer = await self.api.request(method, path, json=body if method == "POST" else None)
        assert answer.status_code == code, f"{step}: {answer.status_code} {answer.text[:1000]}"
        return answer.json()

    async def press_stop(self, now: bool = False) -> dict[str, Any]:
        started = time.monotonic()
        answer = await self.ask("POST", "stop", now=now)
        assert time.monotonic() - started < 1
        assert answer["status"] == "stopping" and answer["stop_requested_at"]
        return answer

    async def ends(self) -> None:
        await asyncio.wait_for(main.app.state.studio_tasks[self.pid], 30)


def _at_the_desk(test, pid: str) -> None:
    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://studio", timeout=60
        ) as api:
            await test(Desk(api, pid))

    asyncio.run(run())


def _rows(sql: str, *params: Any) -> list[Any]:
    with jobs.get_connection() as conn:
        return conn.execute(sql, params).fetchall()


def _count(table: str, where: str = "TRUE") -> int:
    return int(_rows(f"SELECT COUNT(*) FROM {table} WHERE {where}")[0][0])


def _tidy(bill: int) -> None:
    """Nothing is half open, and the studio counts what the provider bills."""
    assert _count("studio_jobs", "status = 'running'") == 0
    assert _count("studio_spend_reservations", "status = 'reserved'") == 0
    assert _count("production_takes", "status = 'running'") == 0
    assert _count("production_shots", "status = 'generating'") == 0
    assert float(_rows("SELECT SUM(cost_actual_usd) FROM productions")[0][0]) == bill


def _ffmpeg_runs() -> bool:
    """The render's own FFmpeg, not that of a test beside this one."""
    pattern = f"ffmpeg.*{worker.jobs_root()}.*master.mp4"
    found = subprocess.run(["pgrep", "-f", pattern], capture_output=True, text=True)
    return bool(found.stdout.strip())


@pytest.fixture
def provider(studio, monkeypatch, tmp_path) -> Provider:
    monkeypatch.setenv("RENDER_JOBS_DIR", str(tmp_path / "jobs"))
    studio.write(cap=100)
    return Provider(monkeypatch)


# Where the run is when the user presses Stop, and the step the studio reports.
PHASES = (
    (KIND.IMAGE, "filming the shots"),
    ("studio art review", "filming the shots"),
    (KIND.VIDEO, "filming the shots"),
    ("studio creative qc", "checking the shots"),
    (KIND.VOICE, "recording the narration"),
    (KIND.SFX, "making the sound"),
    (KIND.MUSIC, "making the sound"),
)


@pytest.mark.timeout(300)
def test_one_film_stopped_in_every_phase(studio, provider) -> None:
    pid = studio.pid

    async def test(desk: Desk) -> None:
        for phase, step in PHASES:
            provider.hold(phase)
            await desk.ask("POST", "produce", 202)
            # Before the narration the draft is rendered to be watched: 7 s, or 20 on a busy machine.
            await asyncio.wait_for(provider.reached.wait(), 120)
            await asyncio.sleep(0.1)  # its neighbours are sent too
            answer = await desk.press_stop()
            before = _count("studio_spend_reservations")
            out = _count(
                "studio_spend_reservations", "status='reserved' AND submitted_at > '-infinity'"
            )
            assert answer["waiting_for"] == out and (await desk.press_stop()) == answer
            seen = (await desk.ask("GET"))["running_job"]
            assert seen["waiting_for"] == out and seen["stop_now"] is False, phase
            await asyncio.sleep(0.2)
            assert (await desk.ask("GET"))["running_job"], f"{phase}: it did not wait"
            provider.go_on.set()
            await desk.ends()

            assert _count("studio_spend_reservations") == before, f"{phase}: something new began"
            late = "studio_spend_reservations r JOIN studio_jobs j USING (job_id)"
            assert _count(late, "r.submitted_at > j.stop_requested_at") == 0, phase
            billed = len(provider.bill)
            _tidy(billed)
            # What was out came back and is kept.
            assert _count("production_assets", "provider = 'sample'") == billed
            state = await desk.ask("GET")
            assert state["status"] == "in_production" and state["running_job"] is None
            assert state["interrupted_run"] is None
            stopped = state["stopped_run"]
            assert (stopped["step"], stopped["by"], stopped["now"]) == (step, "the studio", False)
            assert stopped["open_orders"] == out and stopped["at"]
            assert (await desk.ask("GET", "produce"))["pipeline"]["status"] == "stopped"
            waiting = backlog.read(None)["waiting_on_you"]
            assert [(one["production_id"], one["reason"]) for one in waiting] == [(pid, "decision")]
        provider.hold(None)

        # In the middle of the render: free, so FFmpeg is killed at once.
        await desk.ask("POST", "produce", 202)
        await _until(_ffmpeg_runs, 30)
        pressed = time.monotonic()
        await desk.press_stop()
        await desk.ends()
        print(f"a render stopped in {time.monotonic() - pressed:.2f} s")
        assert time.monotonic() - pressed < 5 and not _ffmpeg_runs()
        assert list(worker.jobs_root().iterdir()) == []
        assert _count("production_assets", "kind = 'master'") == 0
        assert (await desk.ask("GET"))["stopped_run"]["step"] == "cutting the film together"

        # While the finished cut is screened: the cut stays, its notes are missing.
        provider.hold("studio mix review")
        await desk.ask("POST", "produce", 202)
        await asyncio.wait_for(provider.reached.wait(), 60)
        await desk.press_stop()
        provider.go_on.set()
        await desk.ends()

    _at_the_desk(test, pid)
    done = studio.get()
    assert done["status"] == "in_review"
    assert "stopped before" in done["metadata"]["final_review"]["reason"]
    # One order for every picture, clip, line, effect and score: nothing was made twice.
    assert len(provider.bill) == len(set(provider.bill)) == 2 + 3 + 1 + 3 + 1
    _tidy(len(provider.bill))
    assert _count("studio_jobs", "status = 'stopped'") == len(PHASES) + 2
    assert _count("production_assets", "kind = 'master'") == 1


def _all_at_once(monkeypatch) -> None:
    """Every clip is ordered together: no first one alone, and none waits for the one before."""
    monkeypatch.setattr(takes, "PILOT_FROM_SHOTS", 99)
    monkeypatch.setattr(takes.retakes, "follows", lambda _plan: {})


def test_stop_now_gives_up_on_what_is_out(studio, provider, monkeypatch) -> None:
    _all_at_once(monkeypatch)

    async def test(desk: Desk) -> None:
        provider.hold(KIND.VIDEO)
        await desk.ask("POST", "produce", 202)
        await _until(lambda: len(provider.bill) == 5)  # two references and three clips
        assert (await desk.press_stop())["stop_now"] is False
        await asyncio.sleep(0.1)
        assert (await desk.ask("GET"))["running_job"]["waiting_for"] == 3
        pressed = time.monotonic()
        assert (await desk.press_stop(now=True))["stop_now"] is True
        await desk.ends()
        assert time.monotonic() - pressed < 2
        _tidy(5)  # paid for and lost
        stopped = (await desk.ask("GET"))["stopped_run"]
        assert stopped["now"] is True and stopped["open_orders"] == 3
        assert _count("production_assets", "kind = 'video'") == 0
        assert _count("production_shots", "status = 'planned'") == 3
        provider.hold(None)
        assert (await desk.ask("POST", "shoot", 202, wait=True))["shots_generated"] == 3
        _tidy(8)

    _at_the_desk(test, studio.pid)


def test_nothing_to_stop(client, db) -> None:
    pid = _locked(db)
    idle = client.post(f"/internal/productions/{pid}/stop", json={})
    assert (
        idle.status_code == 409 and idle.json()["detail"] == "nothing is running on this production"
    )
    assert client.post("/internal/productions/nobody/stop", json={}).status_code == 404


def test_writing_storyboards_and_plans_stop_too(studio, monkeypatch) -> None:
    studio.write(cap=100)
    provider = Provider(monkeypatch)

    async def stopped(desk: Desk, step: str, held: Any, **body: Any) -> None:
        provider.hold(held)
        answer = asyncio.create_task(desk.ask("POST", step, 409, **body))
        await asyncio.wait_for(provider.reached.wait(), 10)
        await desk.press_stop()
        before = _count("studio_spend_reservations")
        provider.go_on.set()
        assert "stopped, as you asked" in (await answer)["detail"]
        assert _count("studio_spend_reservations") == before
        provider.hold(None)

    async def test(desk: Desk) -> None:
        scenes = (await desk.ask("GET"))["scenes"]
        await stopped(desk, "script", "studio script writing")
        assert (await desk.ask("GET"))["scenes"] == scenes  # the script it had is untouched
        # Stop now answers the request that waits, too.
        provider.hold("studio script review")
        answer = asyncio.create_task(desk.ask("POST", "script", 409))
        await asyncio.wait_for(provider.reached.wait(), 10)
        await desk.press_stop(now=True)
        assert "stopped, as you asked" in (await answer)["detail"]

        await stopped(desk, "storyboard/generate", KIND.IMAGE)
        frames = (await desk.ask("GET"))["metadata"]["script"]["storyboard"]
        assert [f["status"] for f in frames].count("generated") == 1
        provider.hold(None)
        rest = await desk.ask("POST", "storyboard/generate")
        assert rest["generated"] == len(frames) - 1 and rest["remaining"] == 0
        _tidy(len(frames))

        assert (await desk.ask("POST", "shoot", 202, wait=True))["status"] == "complete"
        sp.update_production(
            None,
            desk.pid,
            metadata={
                "reviews": [
                    {"decision": "changes", "notes": "Make it red", "at": "2026-12-26T00:00:00"}
                ]
            },
        )
        await stopped(desk, "changes", "studio change plan")
        assert (await desk.ask("GET", "changes"))["plan"] is None
        # Agreed changes are kept, and carrying on films them.
        plan = (await desk.ask("POST", "changes"))["plan"]
        filmed = [bill for bill in provider.bill if bill[0] == "video"]
        provider.hold(KIND.VIDEO)
        await desk.ask("POST", "apply-changes", 202, plan_id=plan["id"])
        await asyncio.wait_for(provider.reached.wait(), 10)
        await desk.press_stop()
        provider.go_on.set()
        await desk.ends()
        assert (await desk.ask("GET", "changes"))["open_notes"] == []
        assert len([bill for bill in provider.bill if bill[0] == "video"]) == len(filmed) + 1

    _at_the_desk(test, studio.pid)


def test_a_rejected_reference_waits_for_its_redo(studio, provider, monkeypatch) -> None:
    """Stopped between a rejection and the new picture, the bad one is not filmed from."""
    monkeypatch.setattr(takes.studio_references, "_AT_ONCE", 1)
    asked: list[str] = []
    passing = script.SCRIPTS["studio art review"][1]

    def strict_once(prompt: str) -> dict[str, Any]:
        asked.append(prompt)
        return {**passing(prompt), "verdict": "reject"} if len(asked) == 1 else passing(prompt)

    monkeypatch.setitem(
        script.SCRIPTS, "studio art review", ("STUDIO-10-ART-REVIEWER", strict_once)
    )

    async def test(desk: Desk) -> None:
        provider.hold("studio art review")
        await desk.ask("POST", "shoot", 202)
        await asyncio.wait_for(provider.reached.wait(), 10)
        await desk.press_stop()
        provider.go_on.set()
        await desk.ends()
        provider.hold(None)
        assert len(provider.bill) == 1
        report = await desk.ask("POST", "shoot", 202, wait=True)
        assert report["status"] == "complete" and report["references_made"] == 2
        assert len(asked) == 3 and len(provider.bill) == 3 + 3
        assert (
            _count("production_assets", "metadata_json->'art_review'->>'verdict' = 'replaced'") == 1
        )

    _at_the_desk(test, studio.pid)


# ---------------------------------------------------------------------------
# The database and the keeper
# ---------------------------------------------------------------------------


@pytest.fixture
def held(db):
    """This thread works on a job, as if in the process that holds it."""
    pid = _locked(db)
    job = jobs.claim(None, pid, "shoot", owner="this one")
    signal = stop.StopSignal()
    tokens = fence.current_job.set(job), stop.current_stop.set(signal)
    yield pid, job, signal
    stop.current_stop.reset(tokens[1])
    fence.current_job.reset(tokens[0])


def test_the_database_refuses_paid_work_after_a_stop(held) -> None:
    pid, job, signal = held
    waiting = spend.reserve(None, pid, 1)["reservation_id"]
    sent = spend.reserve(None, pid, 2)["reservation_id"]
    assert spend.mark_submitted(None, sent, "gemini")
    kim = storage_audit.current_actor.set(Actor("console key", "aaaaaaaaaaaa"))
    asked = jobs.request_stop(None, pid)
    storage_audit.current_actor.reset(kim)
    assert asked["stop_open_orders"] == jobs.open_orders(None, job.job_id) == 1
    assert (asked["stop_requested_by"], asked["stop_now"]) == ("console key aaaaaaaaaaaa", False)
    assert not signal.asked  # this process has not heard of it yet
    for paid in (
        lambda: spend.reserve(None, pid, 1),
        lambda: spend.reserve_text(None, pid, 0.1, purpose="test"),
        lambda: spend.mark_submitted(None, waiting, "gemini"),
    ):
        signal.asked = False
        with pytest.raises(stop.StopRequested):
            paid()
        assert signal.asked
    assert jobs.stops_asked(None, [job.job_id, "other"]) == {job.job_id: False}
    again = jobs.request_stop(None, pid, now=True)
    assert again["stop_now"] and again["stop_requested_by"] == "console key aaaaaaaaaaaa"
    assert jobs.request_stop(None, pid) == again  # "now" is not taken back
    assert jobs.stops_asked(None, [job.job_id]) == {job.job_id: True}
    # What was sent can still be stored and settled.
    clip = {"kind": "video", "uri": "s3://a/1.mp4", "role": "clip", "cost_usd": 2}
    assert storage_assets.record_asset(None, pid, reservation_id=sent, **clip)["cost_usd"] == 2
    assert jobs.finish(None, job, "stopped") and jobs.request_stop(None, pid) is None


def test_a_reservation_never_slips_past_a_stop(held) -> None:
    """Both wait for one lock: after the answer to a stop nothing can be reserved any more."""
    pid, _job, _signal = held
    made: list[float] = []

    def buy() -> None:
        try:
            while True:
                spend.reserve_text(None, pid, 0.001, purpose="race")
                made.append(time.monotonic())
        except stop.StopRequested:
            return

    context = [__import__("contextvars").copy_context() for _ in range(4)]
    threads = [threading.Thread(target=c.run, args=(buy,)) for c in context]
    for thread in threads:
        thread.start()
    while len(made) < 20:
        time.sleep(0.01)
    jobs.request_stop(None, pid)
    at_answer = _count("studio_spend_reservations")
    for thread in threads:
        thread.join(10)
    assert _count("studio_spend_reservations") == at_answer


@pytest.mark.parametrize("now", [False, True])
def test_a_stop_from_another_process_reaches_the_work(db, quick, monkeypatch, now) -> None:
    monkeypatch.setattr(job_keeper, "STOP_POLL_S", 0.2)
    pid = _locked(db)

    async def test(keeper) -> None:
        held = await keeper.claim(pid, "shoot")
        out = asyncio.Event()  # a clip that is at the provider

        async def work() -> None:
            await asyncio.wait_for(out.wait(), 10)
            stop.check()

        task = _work(keeper, held, work)
        await asyncio.sleep(0.05)
        jobs.request_stop(None, pid, now=now)
        await _until(lambda: held.stopping.asked)
        if not now:
            assert not task.done()
            out.set()
        with pytest.raises(stop.StopRequested):
            await task
        assert _rows("SELECT status, error FROM studio_jobs") == [("stopped", stop.STOPPED)]

    asyncio.run(_with_keeper(test))


def test_a_stop_ends_the_wait_for_another_try(db, storage, monkeypatch) -> None:
    """The provider asks for a minute; a stop does not wait it out."""

    async def agrees(**_kwargs):
        return {"flags": []}, "gemini", "test", "r"

    monkeypatch.setattr(llm, "_call_with_agent_system", agrees)
    monkeypatch.setattr(takes, "RETRY_PAUSE_S", 0.0)
    _all_at_once(monkeypatch)
    pid = _locked(db)
    provider = _Provider()
    make, tried = provider.generate, []

    async def busy(request):
        if request.kind is not KIND.VIDEO:
            return await make(request)
        tried.append(request)
        raise media.ProviderNotCharged("busy", retry_after_s=60)

    provider.generate = busy

    async def test(keeper) -> None:
        held = await keeper.claim(pid, "shoot")
        task = _work(
            keeper, held, lambda: engine.run_shoot(None, pid, {}, registry=_registry(provider))
        )
        await _until(lambda: len(tried) == 3)
        await asyncio.sleep(0.2)
        pressed = time.monotonic()
        await asyncio.to_thread(functools.partial(jobs.request_stop, None, pid))
        held.stop()
        with pytest.raises(stop.StopRequested):
            await task
        assert time.monotonic() - pressed < 2 and len(tried) == 3

    asyncio.run(_with_keeper(test))
    report = sp.get_production(None, pid)["metadata"]["shoot"]
    assert report["status"] == "stopped" and report["shots_generated"] == 0
    assert _count("production_shots", "status = 'planned'") == 4


def test_a_model_call_is_not_tried_again_after_a_stop(monkeypatch) -> None:
    signal = stop.StopSignal()
    sent = []

    async def refused(*_args, **_kwargs):
        sent.append(time.monotonic())
        threading.Timer(0.1, signal.ask).start()
        return httpx.Response(503, headers={"Retry-After": "30"})

    monkeypatch.setattr(transport, "_post_once", refused)
    ask = functools.partial(
        transport._post_with_retry,
        "https://example.test/llm",
        json_payload={},
        headers={},
        timeout=5.0,
        call_context="unit-test",
    )

    async def test() -> None:
        stop.current_stop.set(signal)
        for _ in range(2):  # the second is another provider, asked in its place
            with pytest.raises(stop.StopRequested):
                await ask()

    asyncio.run(test())
    assert len(sent) == 1 and time.monotonic() - sent[0] < 5


def test_free_work_ends_at_once_and_its_neighbours_are_waited_for() -> None:
    ended: list[str] = []

    async def job(name: str, seconds: float) -> str:
        try:
            await asyncio.sleep(seconds)
            stop.check()
            return name
        finally:
            ended.append(name)

    async def test() -> None:
        assert await stop.unless_stopped(job("no stop button here", 0)) == "no stop button here"
        signal = stop.StopSignal()
        stop.current_stop.set(signal)
        assert await stop.all_done(job("a", 0), job("b", 0.01)) == ["a", "b"]
        assert await stop.unless_stopped(job("c", 0)) == "c"
        await stop.pause(0)
        ended.clear()
        asyncio.get_running_loop().call_later(0.05, signal.ask)
        with pytest.raises(stop.StopRequested):
            await stop.unless_stopped(job("render", 60))
        assert ended == ["render"]
        with pytest.raises(stop.StopRequested):
            await stop.all_done(job("quick", 0), job("slow", 0.1))
        assert ended == ["render", "quick", "slow"]
        with pytest.raises(stop.StopRequested):
            await stop.pause(60)
        await signal.wait()  # asked already

    asyncio.run(test())

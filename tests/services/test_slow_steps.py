"""Steps that take a while go on when nobody waits for them (``Prefer: respond-async``)."""

from __future__ import annotations

import asyncio
import importlib
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import pytest
from test_idea_to_master import IDEA, studio  # noqa: F401
from test_live_job_recovery import database, live  # noqa: F401
from test_stop_button import Provider
from test_studio_productions import client, db, pg_dsn  # noqa: F401
from test_studio_render import storage  # noqa: F401

gateway = importlib.import_module("api_gateway.main")
gateway_proxy = importlib.import_module("api_gateway.proxy")
gateway_settings = importlib.import_module("api_gateway.settings")
jobs = importlib.import_module("orchestrator.storage_jobs")
main = importlib.import_module("orchestrator.main")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")

LATER = {"Prefer": "wait=5, respond-async"}


class Page:
    """The console: it asks, goes away, and looks again later."""

    def __init__(self, api: httpx.AsyncClient, provider: Provider) -> None:
        self.api = api
        self.provider = provider
        self.pid = ""

    async def ask(self, method: str, step: str = "", code: int = 200, **body: Any) -> Any:
        path = f"/internal/productions/{self.pid}{'/' if step else ''}{step}"
        answer = await self.api.request(method, path, json=body if method == "POST" else None)
        assert answer.status_code == code, f"{step}: {answer.status_code} {answer.text[:500]}"
        return answer.json()

    async def leave(self, step: str, what: str, **body: Any) -> dict[str, Any]:
        """Start a step and go; it is now waiting for the model. Gives what the page shows."""
        self.provider.hold(what)
        path = f"/internal/productions/{self.pid}/{step}"
        started = await self.api.post(path, json=body, headers=LATER)
        assert started.status_code == 202, started.text
        assert started.json()["running"] is True and started.json()["production_id"] == self.pid
        await asyncio.wait_for(self.provider.reached.wait(), 10)
        shown = await self.ask("GET")
        assert shown["running_job"]["kind"] == started.json()["kind"]
        assert shown["step_problem"] is None
        # Meanwhile nobody can start it twice.
        again = await self.api.post(path, json=body)
        assert again.status_code == 409 and "already working" in again.text
        return shown["running_job"]

    async def come_back(self) -> dict[str, Any]:
        self.provider.go_on.set()
        await asyncio.wait_for(main.app.state.studio_tasks[self.pid], 30)
        shown = await self.ask("GET")
        assert shown["running_job"] is None
        return shown


@pytest.fixture
def at_the_page(studio, monkeypatch):
    def run(test: Callable[[Page], Awaitable[None]]) -> None:
        async def on_one_loop() -> None:
            transport = httpx.ASGITransport(app=main.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://t") as api:
                page = Page(api, Provider(monkeypatch))
                made = await api.post("/internal/productions", json={"title": "The Kite"})
                page.pid = made.json()["production_id"]
                await test(page)

        asyncio.run(on_one_loop())

    return run


def test_every_step_keeps_its_result(at_the_page) -> None:
    async def story(page: Page) -> None:
        job = await page.leave("producer", "studio producer intake", message=IDEA)
        assert job["asked"] == {"text": IDEA, "picked": False}
        shown = await page.come_back()
        chat = shown["metadata"]["producer"]["chat"]
        assert [line["role"] for line in chat] == ["user", "producer"] and shown["brief"]

        await page.leave("rights-review", "studio rights review")
        assert (await page.come_back())["metadata"]["rights_review"]["checked_by"] == "model"
        await page.ask("POST", "lock-brief", cost_cap_usd=50)

        job = await page.leave("script", "studio script writing")
        assert job["asked"] == {"text": "", "picked": False}
        shown = await page.come_back()
        assert shown["metadata"]["script"]["status"] == "ready" and shown["scenes"]

        page.provider.hold("nothing")
        path = f"/internal/productions/{page.pid}/storyboard/generate"
        assert (await page.api.post(path, json={}, headers=LATER)).status_code == 202
        shown = await page.come_back()
        frames = shown["metadata"]["script"]["storyboard"]
        assert frames and {f["status"] for f in frames} == {"generated"}
        path = f"/internal/productions/{page.pid}/generate"
        image = {"kind": "image", "prompt": "a kite over the sea", "role": "poster"}
        assert (await page.api.post(path, json=image, headers=LATER)).status_code == 202
        await page.come_back()
        posters = [
            a
            for a in storage_assets.list_assets(None, page.pid, kind="image")
            if a["role"] == "poster"
        ]
        assert len(posters) == 1

        note = {"decision": "changes", "notes": "Make the first shot night", "at": "2026-12-26"}
        sp.update_production(None, page.pid, status="in_production", metadata={"reviews": [note]})
        job = await page.leave("changes", "studio change plan", notes="And slower")
        assert job["asked"]["text"] == "And slower" and job["step"] in {None, "reading your notes"}
        assert (await page.ask("GET", "changes"))["busy"] == "notes"
        await page.come_back()
        waiting = await page.ask("GET", "changes")
        assert waiting["plan"]["items"] and len(waiting["open_notes"]) == 2
        assert waiting["busy"] is None and waiting["step_problem"] is None

    at_the_page(story)


def test_a_step_that_breaks_off_says_so_later(at_the_page, monkeypatch) -> None:
    intake = importlib.import_module("orchestrator.studio_intake")

    async def story(page: Page) -> None:
        turn = intake.producer_turn

        async def broken(**_kwargs: Any) -> Any:
            raise ValueError("the Producer lost the line")

        monkeypatch.setattr(intake, "producer_turn", broken)
        path = f"/internal/productions/{page.pid}/producer"
        started = await page.api.post(path, json={"message": IDEA}, headers=LATER)
        assert started.status_code == 202
        problem = (await page.come_back())["step_problem"]
        assert problem["kind"] == "producer" and problem["how"] == "failed" and problem["at"]
        assert problem["error"] == "the Producer lost the line"
        # The person's words are not lost with it.
        assert problem["asked"] == {"text": IDEA, "picked": False}
        # The next one that works ends the matter.
        monkeypatch.setattr(intake, "producer_turn", turn)
        await page.ask("POST", "producer", message=IDEA)
        assert (await page.ask("GET"))["step_problem"] is None

    at_the_page(story)


def test_stop_works_on_every_step(at_the_page) -> None:
    async def story(page: Page) -> None:
        async def stop(step: str, what: str, *, now: bool, **body: Any) -> dict[str, Any]:
            await page.leave(step, what, **body)
            await page.ask("POST", "stop", now=now)
            if not now:
                page.provider.go_on.set()
            shown = await page.come_back()
            assert shown["step_problem"]["how"] == "stopped"
            return shown

        # At once: nothing of the turn is kept.
        shown = await stop("producer", "studio producer intake", now=True, message=IDEA)
        assert "producer" not in shown["metadata"]
        await page.ask("POST", "producer", message=IDEA)
        await stop("rights-review", "studio rights review", now=True)
        await page.ask("POST", "rights-review")
        await page.ask("POST", "lock-brief", cost_cap_usd=50)
        # Between two calls of the writers: the next one is not made.
        shown = await stop("script", "studio script writing", now=False)
        assert "script" not in shown["metadata"] and not shown["scenes"]
        assert (await page.ask("POST", "script"))["status"] == "ready"

    at_the_page(story)


def test_the_benchmark_runs_without_a_page_and_can_be_stopped(client, db, monkeypatch) -> None:
    llm = importlib.import_module("orchestrator.llm_delegation")
    monkeypatch.delenv("STUDIO_MEDIA_PROVIDER", raising=False)
    calls: list[str] = []

    async def story() -> None:
        reached, go_on = asyncio.Event(), asyncio.Event()

        async def model(**kwargs: Any) -> Any:
            calls.append(kwargs["call_context"])
            reached.set()
            await go_on.wait()
            return None, "gemini", "m", "r"

        monkeypatch.setattr(llm, "_call_with_agent_system", model)
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as api:
            path = "/internal/studio/benchmark"
            assert (await api.post(path, json={}, headers=LATER)).status_code == 202
            await asyncio.wait_for(reached.wait(), 10)
            assert (await api.get(path)).json()["last_started"]["status"] == "running"
            # A restore would replace what it counts, and a second one would cost twice.
            busy = await api.post(path, json={})
            assert busy.status_code == 409 and "benchmark" in busy.json()["detail"]
            stopped = await api.post(f"{path}/stop")
            assert stopped.json()["status"] == "stopping"
            go_on.set()
            await asyncio.wait_for(main.app.state.studio_tasks["studio"], 10)
            after = (await api.get(path)).json()
            assert after["runs"] == [] and after["last_started"]["status"] == "stopped"
            assert (await api.post(f"{path}/stop")).status_code == 409

    asyncio.run(story())
    assert len(calls) == 1
    with sp.get_connection() as conn:
        (left,) = conn.execute(
            "SELECT COUNT(*) FROM studio_spend_reservations WHERE status = 'reserved'"
        ).fetchone()
    assert left == 0


@pytest.mark.timeout(120)
def test_a_killed_studio_says_that_the_step_broke_off(live) -> None:
    live.start(LIVE_SLOW_MODEL_S="30")
    made = live.api.post("/internal/productions", json={"title": "Once"})
    live.pid = made.json()["production_id"]
    talk = f"/internal/productions/{live.pid}/producer"
    assert live.api.post(talk, json={"message": IDEA}, headers=LATER).status_code == 202
    assert live.ask("GET")["running_job"]["asked"]["text"] == IDEA
    live.kill()
    live.start()
    live.until(lambda: live.ask("GET")["step_problem"], "not noticed", 10)
    problem = live.ask("GET")["step_problem"]
    assert problem["how"] == "interrupted" and problem["asked"]["text"] == IDEA
    live.check_tidy()


def test_the_gateway_passes_it_on(monkeypatch) -> None:
    """What was asked about an action goes through, and so does what the answer says of it."""
    from fastapi.testclient import TestClient

    monkeypatch.setattr(gateway_settings, "INTERNAL_SERVICE_API_KEY", "inside")
    monkeypatch.setattr(gateway_settings, "ORCHESTRATOR_ADMIN_API_KEY", "admin")
    started = {"production_id": "p1", "kind": "producer", "running": True, "status": "started"}
    said = {"production_id": "p1", "reply": "Hi", "questions": [], "brief": {}, "brief_issues": [],
            "source": "model", "estimate": {}}  # fmt: skip
    answers = [
        httpx.Response(202, json=started, headers={"Idempotency-Replayed": "false"}),
        httpx.Response(200, json=said, headers={"Idempotency-Replayed": "true"}),
        httpx.Response(409, json={"detail": "still working"}, headers={"Retry-After": "3"}),
        httpx.Response(500, json={"detail": "broke"}, headers={"Idempotency-Replayed": "false"}),
    ]
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return answers[len(seen) - 1]

    monkeypatch.setattr(
        gateway_proxy,
        "create_internal_client",
        lambda timeout=0, **_: httpx.AsyncClient(transport=httpx.MockTransport(answer)),
    )
    api = TestClient(gateway.app, headers={"x-api-key": "admin", "Idempotency-Key": "k1"})
    path = "/v1/productions/p1/producer"
    first = api.post(path, json={"message": "hi"}, headers={"Prefer": "respond-async"})
    assert first.status_code == 202 and first.headers["idempotency-replayed"] == "false"
    assert (seen[0].headers["idempotency-key"], seen[0].headers["prefer"]) == (
        "k1",
        "respond-async",
    )
    second = api.post(path, json={"message": "hi"})
    assert second.status_code == 200 and second.headers["idempotency-replayed"] == "true"
    assert "prefer" not in seen[1].headers
    third = api.post(path, json={"message": "hi"})
    assert third.status_code == 409 and third.headers["retry-after"] == "3"
    fourth = api.post(path, json={"message": "hi"})
    assert fourth.status_code == 502 and fourth.headers["idempotency-replayed"] == "false"

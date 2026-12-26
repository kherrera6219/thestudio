"""A paid job counts from the moment it is sent, unless the provider clearly refused it."""

from __future__ import annotations

import asyncio
import importlib
import sys
import threading
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

activity = importlib.import_module("orchestrator.studio.activity")
config = importlib.import_module("orchestrator.llm_delegation.config")
cost = importlib.import_module("orchestrator.studio.cost")
delegation = importlib.import_module("orchestrator.llm_delegation")
elevenlabs = importlib.import_module("orchestrator.studio.providers.elevenlabs")
gemini = importlib.import_module("orchestrator.studio.providers.gemini")
gen = importlib.import_module("orchestrator.studio_generation")
jobs = importlib.import_module("orchestrator.studio_jobs")
mp = importlib.import_module("orchestrator.studio.media_providers")
providers = importlib.import_module("orchestrator.llm_delegation.providers")
settling = importlib.import_module("orchestrator.spend_settling")
spend = importlib.import_module("orchestrator.storage_spend")
sp = importlib.import_module("orchestrator.storage_productions")
text_spend = importlib.import_module("orchestrator.studio_text_spend")
xai = importlib.import_module("orchestrator.studio.providers.xai")

from test_studio_productions import client, db, pg_dsn  # noqa: F401
from test_studio_shoot import _locked, legal_clear, storage  # noqa: F401

ESTIMATE = 1.5  # six seconds at $0.25
VIDEO = mp.MediaRequest(kind=mp.MediaKind.VIDEO, prompt="a lighthouse", duration_s=6)
DONE = {
    "status": "done",
    "video": {"url": "https://files.example/v.mp4", "duration": 6},
    "usage": {"cost_in_usd_ticks": 12_000_000_000},
}


@pytest.fixture(autouse=True)
def _no_monthly_cap(monkeypatch) -> None:
    monkeypatch.delenv(spend.MONTHLY_CAP_ENV, raising=False)


def _factory(handler):
    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _xai(handler) -> mp.MediaProviderRegistry:
    registry = mp.MediaProviderRegistry()
    registry.register(
        xai.XaiVideoProvider(
            api_key="k", video_per_second=0.25, client_factory=_factory(handler), poll_seconds=0
        )
    )
    return registry


def _grok(final=None, *, post=None):
    """Grok's side of one job; ``post`` answers the order, ``final`` is how the job ends."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return post(request) if post else httpx.Response(200, json={"request_id": "req-1"})
        if "/videos/" in request.url.path:
            return httpx.Response(200, json=final or DONE)
        return httpx.Response(200, content=b"mp4")

    return handler


def _run(pid: str, registry, media=VIDEO):
    return jobs.run_job(None, registry, pid, media, {}, role="clip")


def _row(purpose: str = "clip") -> dict:
    """The job's one reservation; Legal's reading of the prompt has its own."""
    names = ("status", "actual_usd", "submitted_at", "provider", "provider_job_id", "purpose")
    with spend.get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"SELECT {', '.join(names)} FROM studio_spend_reservations WHERE purpose LIKE %s",
            (f"{purpose}%",),
        )
        (row,) = cur.fetchall()
    return dict(zip(names, row, strict=True))


def _charged(pid: str) -> float:
    return float(sp.get_production(None, pid)["cost_actual_usd"] or 0)


async def _cancel_when(started: asyncio.Event, coro, *, times: int = 1) -> None:
    task = asyncio.create_task(coro)
    await asyncio.wait_for(started.wait(), 10)
    for _ in range(times):
        task.cancel()
        await asyncio.sleep(0)
    with pytest.raises(asyncio.CancelledError):
        await task


# --- Media jobs -------------------------------------------------------------------


def test_cancelled_before_it_is_sent_is_released(db, monkeypatch) -> None:
    pid = _locked(db)

    async def run() -> None:
        started = asyncio.Event()

        async def legal(_text):
            started.set()
            await asyncio.sleep(60)

        monkeypatch.setattr(gen, "review_prompt", legal)
        await _cancel_when(started, _run(pid, _xai(_grok())))

    asyncio.run(run())
    row = _row()
    assert row["status"] == "released" and row["submitted_at"] is None
    assert _charged(pid) == 0


@pytest.mark.parametrize("times", [1, 3])
def test_cancelled_after_it_is_sent_settles_at_the_estimate(db, legal_clear, times) -> None:
    pid = _locked(db)

    async def run() -> None:
        started = asyncio.Event()

        async def hang(_request):
            # The spend record already says so while the order is on its way.
            assert _row()["submitted_at"] is not None and _row()["provider"] == "xai"
            started.set()
            await asyncio.sleep(60)

        await _cancel_when(started, _run(pid, _xai(hang)), times=times)

    asyncio.run(run())
    row = _row()
    assert row["status"] == "settled" and float(row["actual_usd"]) == ESTIMATE
    assert "CancelledError" in row["purpose"]
    assert _charged(pid) == pytest.approx(ESTIMATE)


def _raises(error: Exception):
    def post(_request):
        raise error

    return post


@pytest.mark.parametrize(
    ("post", "error", "owed"),
    [
        (_raises(RuntimeError("a bug")), RuntimeError, ESTIMATE),
        (_raises(httpx.ReadError("gone")), mp.ProviderCharged, ESTIMATE),
        (lambda _r: httpx.Response(503, text="busy"), mp.ProviderError, ESTIMATE),
        (lambda _r: httpx.Response(408, text="slow"), mp.ProviderError, ESTIMATE),
        (lambda _r: httpx.Response(200, json={}), mp.ProviderError, ESTIMATE),
        (lambda _r: httpx.Response(200, text="<html>"), mp.ProviderCharged, ESTIMATE),
        (lambda _r: httpx.Response(401, text="bad key"), mp.ProviderNotCharged, 0),
        (lambda _r: httpx.Response(422, text="bad size"), mp.ProviderNotCharged, 0),
        (lambda _r: httpx.Response(429, text="slow down"), mp.ProviderNotCharged, 0),
        (_raises(httpx.ConnectError("down")), mp.ProviderNotCharged, 0),
    ],
)
def test_only_a_clear_refusal_is_free(db, legal_clear, post, error, owed) -> None:
    pid = _locked(db)
    with pytest.raises(error):
        asyncio.run(_run(pid, _xai(_grok(post=post))))
    row = _row()
    assert row["status"] == ("settled" if owed else "released")
    assert row["submitted_at"] is not None
    assert _charged(pid) == pytest.approx(owed)


def test_the_provider_id_and_real_price_are_kept(db, storage, legal_clear) -> None:
    pid = _locked(db)
    asset = asyncio.run(_run(pid, _xai(_grok())))
    row = _row()
    assert row["provider_job_id"] == "req-1" and row["status"] == "settled"
    assert asset["cost_usd"] == pytest.approx(1.2) == float(row["actual_usd"])


@pytest.mark.parametrize(
    ("final", "owed"),
    [
        ({**DONE, "video": {"respect_moderation": False}}, 1.2),
        ({"status": "done", "video": {}}, ESTIMATE),
        ({"status": "failed", "error": {"code": "permission_denied"}}, 0),
        ({"status": "failed", "error": {"message": "busy"}}, ESTIMATE),
        ({"status": "failed", "usage": {"cost_in_usd_ticks": 0}}, 0),
    ],
)
def test_what_a_lost_grok_job_costs(db, legal_clear, monkeypatch, final, owed) -> None:
    async def no_rewrite(*_args):
        return None

    monkeypatch.setattr(gen, "rewrite_prompt", no_rewrite)
    pid = _locked(db)
    with pytest.raises((mp.ProviderError, gen.GenerationEscalated)):
        asyncio.run(_run(pid, _xai(_grok(final))))
    assert _row()["provider_job_id"] == "req-1"
    assert _charged(pid) == pytest.approx(owed)


def _rewrites(monkeypatch) -> None:
    async def rewrite(*_args):
        return "a calm lighthouse"

    monkeypatch.setattr(gen, "rewrite_prompt", rewrite)


def test_a_refused_order_leaves_only_the_second_one_open(db, legal_clear, monkeypatch) -> None:
    _rewrites(monkeypatch)
    pid = _locked(db)
    answers = [httpx.Response(400, text="violates the usage policy"), httpx.Response(500)]
    with pytest.raises(mp.ProviderError, match="500"):
        asyncio.run(_run(pid, _xai(_grok(post=lambda _r: answers.pop(0)))))
    assert _charged(pid) == pytest.approx(ESTIMATE)


def test_cancelled_during_the_rewrite_of_a_refused_order_is_free(
    db, legal_clear, monkeypatch
) -> None:
    pid = _locked(db)

    async def run() -> None:
        started = asyncio.Event()

        async def rewrite(*_args):
            started.set()
            await asyncio.sleep(60)

        monkeypatch.setattr(gen, "rewrite_prompt", rewrite)
        refuse = _grok(post=lambda _r: httpx.Response(400, text="against the policy"))
        await _cancel_when(started, _run(pid, _xai(refuse)))

    asyncio.run(run())
    assert _row()["status"] == "released" and _charged(pid) == 0


def test_a_withheld_clip_is_added_to_the_one_that_replaced_it(
    db, storage, legal_clear, monkeypatch
) -> None:
    _rewrites(monkeypatch)
    pid = _locked(db)
    finals = [{**DONE, "video": {"respect_moderation": False}}, DONE]

    def handler(request: httpx.Request) -> httpx.Response:
        polling = request.method == "GET" and "/videos/" in request.url.path
        return _grok(finals.pop(0) if polling else None)(request)

    asset = asyncio.run(_run(pid, _xai(handler)))
    assert asset["cost_usd"] == pytest.approx(2.4) and _charged(pid) == pytest.approx(2.4)


def test_nothing_is_sent_when_it_cannot_be_recorded(db, legal_clear, monkeypatch) -> None:
    pid = _locked(db)
    sent: list = []
    registry = _xai(_grok(post=sent.append))
    monkeypatch.setattr(spend, "mark_submitted", lambda *_a: False)
    with pytest.raises(mp.ProviderNotCharged, match="closed before"):
        asyncio.run(_run(pid, registry))
    assert sent == [] and _row()["status"] == "released"


def test_an_id_that_cannot_be_saved_does_not_lose_the_clip(
    db, storage, legal_clear, monkeypatch
) -> None:
    def broken(*_args):
        raise RuntimeError("database is down")

    monkeypatch.setattr(spend, "save_provider_job", broken)
    pid = _locked(db)
    assert asyncio.run(_run(pid, _xai(_grok())))["cost_usd"] == pytest.approx(1.2)


def test_a_reservation_that_cannot_be_closed_stays_open(db, legal_clear, monkeypatch) -> None:
    def broken(*_args, **_kwargs):
        raise RuntimeError("database is down")

    monkeypatch.setattr(spend, "settle_without_asset", broken)
    pid = _locked(db)
    with pytest.raises(mp.ProviderError, match="500"):
        asyncio.run(_run(pid, _xai(_grok(post=lambda _r: httpx.Response(500)))))
    assert _row()["status"] == "reserved"  # still counts, and is closed later


def test_dry_run_is_never_marked_as_sent(db, legal_clear) -> None:
    pid = _locked(db)
    asyncio.run(_run(pid, mp.dry_run_registry()))
    assert _row()["submitted_at"] is None and _charged(pid) == 0


def test_every_adapter_records_the_order_before_it_goes_out() -> None:
    log: list[str] = []

    async def sending(provider: str) -> None:
        log.append(f"sending {provider}")

    async def accepted(job_id: str) -> None:
        log.append(f"id {job_id}")

    def handler(request: httpx.Request) -> httpx.Response:
        log.append("post")
        if "elevenlabs" in request.url.host:
            return httpx.Response(200, content=b"mp3", headers={"request-id": "el-1"})
        block = {"type": "image", "data": "AA=="}
        steps = [{"type": "model_output", "content": [block]}]
        return httpx.Response(200, json={"id": "g-1", "steps": steps})

    registry = mp.MediaProviderRegistry()
    registry.register(
        gemini.GeminiMediaProvider(
            mp.MediaKind.IMAGE,
            api_key="k",
            rates=cost.Rates(image_per_item=0.1),
            client_factory=_factory(handler),
        )
    )
    registry.register(
        elevenlabs.ElevenLabsSfxProvider(
            api_key="k", sfx_per_second=0.01, client_factory=_factory(handler)
        )
    )
    job = mp.PaidJob(on_sending=sending, on_accepted=accepted)

    async def run() -> None:
        mp.current_paid_job.set(job)
        await registry.generate(mp.MediaRequest(kind=mp.MediaKind.IMAGE, prompt="x"))
        await registry.generate(mp.MediaRequest(kind=mp.MediaKind.SFX, prompt="x", duration_s=5))

    asyncio.run(run())
    assert log == ["sending gemini", "post", "id g-1", "sending elevenlabs", "post", "id el-1"]
    assert job.open_orders == 0 and job.owed(9) == pytest.approx(0.15)


def test_a_reservation_made_during_a_cancellation_is_released(db) -> None:
    pid = _locked(db)

    async def run() -> None:
        loop, started, go = asyncio.get_running_loop(), asyncio.Event(), threading.Event()

        def reserve():
            loop.call_soon_threadsafe(started.set)
            go.wait(10)
            return spend.reserve(None, pid, 1.0, purpose="clip")

        loop.call_later(0.2, go.set)
        await _cancel_when(started, settling.hold(None, reserve))

    asyncio.run(run())
    assert _row()["status"] == "released"


# --- Writing calls ----------------------------------------------------------------

ROUTE = {"provider": "openai", "model": "gpt-6.1-terrea"}


def _text(monkeypatch, post, *, route=ROUTE) -> tuple[float, list[int]]:
    """One counted call through the real transport. Returns what it held and the attempts."""
    attempts: list[int] = []

    class Client:
        def __init__(self, **_given) -> None: ...

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc) -> bool:
            return False

        async def post(self, url, json, headers, params=None):
            attempts.append(1)
            return await post(len(attempts))

    async def no_wait(_delay) -> None: ...

    monkeypatch.setattr(delegation, "OPENAI_API_KEY", "k")
    monkeypatch.setattr(delegation.httpx, "AsyncClient", Client)
    transport = importlib.import_module("orchestrator.llm_delegation.transport")
    monkeypatch.setattr(transport, "_send_rho_traffic_control", lambda **_k: no_wait(0))
    monkeypatch.setattr(delegation, "_LLM_RETRY_BASE_SECONDS", 0)
    monkeypatch.setattr(providers, "is_circuit_open", lambda _p: False)

    async def run() -> None:
        with activity.studio_work():
            async with text_spend.counted(route, "Read.", purpose="test"):
                await delegation._call_with_recommendation(
                    recommendation=route, prompt="Read.", call_context="test"
                )

    held = text_spend.reservation_usd(route["provider"], route["model"], "Read.")
    try:
        asyncio.run(run())
    except httpx.HTTPError, asyncio.CancelledError:
        pass
    return held, attempts


def _fails(error: BaseException):
    async def post(_attempt):
        raise error

    return post


def _answers(status: int, body=None):
    async def post(_attempt):
        if body is None:
            return httpx.Response(status, text="no")
        return httpx.Response(status, json=body)

    return post


@pytest.mark.parametrize(
    ("post", "lost", "tries"),
    [
        (_fails(httpx.ReadTimeout("")), 1, 1),
        (_fails(httpx.ReadError("")), 1, 1),
        (_fails(httpx.RemoteProtocolError("")), 3, 3),  # each attempt may be billed
        (_fails(asyncio.CancelledError()), 1, 1),
        (_answers(200), 1, 1),  # not JSON: answered, but the price is unknown
        (_fails(httpx.ConnectError("")), 0, 3),
        (_fails(httpx.ConnectTimeout("")), 0, 3),
        (_answers(400), 0, 1),
        (_answers(429), 0, 3),
    ],
)
def test_a_writing_call_sent_and_lost_is_counted(db, monkeypatch, post, lost, tries) -> None:
    held, attempts = _text(monkeypatch, post)
    row = _row("test")
    assert len(attempts) == tries
    assert row["status"] == ("settled" if lost else "released")
    assert float(row["actual_usd"]) == pytest.approx(held * lost)


def test_a_real_cancellation_of_a_sent_writing_call_is_counted(db, monkeypatch) -> None:
    async def post(_attempt):
        asyncio.get_running_loop().call_soon(asyncio.current_task().cancel)
        await asyncio.sleep(60)

    held, _attempts = _text(monkeypatch, post)
    assert float(_row("test")["actual_usd"]) == pytest.approx(held)


def test_reported_tokens_add_to_the_estimate_of_a_lost_attempt(db, monkeypatch) -> None:
    async def post(attempt):
        if attempt == 1:
            raise httpx.RemoteProtocolError("")
        usage = {"input_tokens": 0, "output_tokens": 100_000}
        return httpx.Response(200, json={"output_text": "{}", "usage": usage})

    held, attempts = _text(monkeypatch, post)
    call = {"input_tokens": 0, "output_tokens": 100_000, "cached_input_tokens": 0}
    billed = text_spend.billed_usd([{**ROUTE, **call, "cache_write_tokens": 0}], held)
    assert len(attempts) == 2 and billed > held
    assert float(_row("test")["actual_usd"]) == pytest.approx(held + billed)


def test_a_lost_fallback_call_is_priced_for_its_own_model(db, monkeypatch) -> None:
    route = {
        "provider": "ollama",
        "model": "local",
        "fallback_provider": "openai",
        "fallback_model": "some-model",
    }
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    held, _attempts = _text(monkeypatch, _fails(httpx.ReadTimeout("")), route=route)
    assert held == 0  # the local model is free, the fallback is not
    expected = text_spend.reservation_usd("openai", "some-model", "Read.")
    assert float(_row("test")["actual_usd"]) == pytest.approx(expected) and expected > 0

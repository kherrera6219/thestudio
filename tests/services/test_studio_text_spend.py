"""Writing and review calls count toward the production's cap and the monthly cap."""

from __future__ import annotations

import asyncio
import importlib
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

from test_studio_generation import _locked
from test_studio_productions import client, db, pg_dsn  # noqa: F401

activity = importlib.import_module("orchestrator.studio.activity")
benchmark = importlib.import_module("orchestrator.studio_benchmark")
config = importlib.import_module("orchestrator.llm_delegation.config")
delegation = importlib.import_module("orchestrator.llm_delegation")
intake = importlib.import_module("orchestrator.studio_intake")
providers = importlib.import_module("orchestrator.llm_delegation.providers")
spend = importlib.import_module("orchestrator.storage_spend")
text_spend = importlib.import_module("orchestrator.studio_text_spend")

sp = importlib.import_module("orchestrator.storage_productions")

LEGAL = "STUDIO-30-LEGAL"


def _call(pid: str = "", *, studio: bool = False):
    async def run():
        with activity.for_production(pid):
            if studio:
                with activity.studio_work():
                    return await intake._call_json(LEGAL, "Read this.", "studio test")
            return await intake._call_json(LEGAL, "Read this.", "studio test")

    return asyncio.run(run())


def _answers(monkeypatch, *, tokens=(1000, 2000), answer=None, model="gemini-4-carbon"):
    calls = []

    async def fake(**_kwargs):
        calls.append(1)
        if tokens:
            config.note_billed_usage("gemini", model, *tokens)
        return answer, "gemini", model, "primary"

    monkeypatch.setattr(delegation, "_call_with_agent_system", fake)
    return calls


def _rows(db) -> list[tuple]:
    with spend.get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT production_id, status, actual_usd, amount_usd, purpose "
            "FROM studio_spend_reservations ORDER BY created_at"
        )
        return cur.fetchall()


def _draft(client) -> str:
    return client.post("/internal/productions", json={"title": "D"}).json()["production_id"]


def test_a_draft_pays_for_its_calls_by_the_token(client, db, monkeypatch) -> None:
    pid = _draft(client)
    _answers(monkeypatch, answer={"flags": []})
    assert _call(pid)[0] == {"flags": []}
    # 1,000 tokens in at $4 and 2,000 out at $20 a million.
    assert sp.get_production(None, pid)["cost_actual_usd"] == pytest.approx(0.044)
    (row,) = _rows(db)
    assert row[0] == pid and row[1] == "settled" and row[4] == "studio test"
    assert float(row[3]) > float(row[2])  # it held more than it used


def test_an_unusable_reply_is_paid_for_and_no_reply_is_free(client, db, monkeypatch) -> None:
    pid = _draft(client)
    _answers(monkeypatch, answer=None)
    assert _call(pid) == (None, "")
    assert sp.get_production(None, pid)["cost_actual_usd"] == pytest.approx(0.044)
    _answers(monkeypatch, tokens=None)
    _call(pid)
    assert sp.get_production(None, pid)["cost_actual_usd"] == pytest.approx(0.044)
    assert [r[1] for r in _rows(db)] == ["settled", "released"]


def test_a_call_that_breaks_settles_what_it_used(client, db, monkeypatch) -> None:
    pid = _draft(client)

    async def fake(**_kwargs):
        config.note_billed_usage("gemini", "gemini-4-carbon", 1000, 2000)
        raise RuntimeError("bad reply")

    monkeypatch.setattr(delegation, "_call_with_agent_system", fake)
    assert _call(pid) == (None, "")
    assert sp.get_production(None, pid)["cost_actual_usd"] == pytest.approx(0.044)


def test_the_caps_stop_a_call_before_it_is_made(client, db, monkeypatch) -> None:
    monkeypatch.delenv(spend.MONTHLY_CAP_ENV, raising=False)
    pid = _locked(client, monkeypatch, cap=40)
    with spend.get_connection() as conn, conn.cursor() as cur:
        cur.execute("UPDATE productions SET cost_cap_usd = 0.05")
    calls = _answers(monkeypatch)
    with pytest.raises(spend.SpendRefused, match="production's") as info:
        _call(pid)
    assert info.value.scope == "production" and calls == []
    monkeypatch.setenv(spend.MONTHLY_CAP_ENV, "0.05")
    with pytest.raises(spend.SpendRefused, match="monthly cap"):
        _call(_draft(client))
    assert calls == []


def test_a_refused_call_answers_409_with_the_reason(client, db, monkeypatch) -> None:
    pid = _draft(client)
    monkeypatch.setenv(spend.MONTHLY_CAP_ENV, "0")
    _answers(monkeypatch)
    out = client.post(f"/internal/productions/{pid}/producer", json={"message": "A paper boat"})
    assert out.status_code == 409 and "monthly cap" in out.json()["detail"]


def test_the_benchmark_counts_toward_the_month_alone(client, db, monkeypatch) -> None:
    _answers(monkeypatch)
    _call(studio=True)
    ((production_id, status, *_rest),) = _rows(db)
    assert production_id is None and status == "settled"
    assert spend.spend_summary(None)["settled_usd"] == pytest.approx(0.044)
    # An interrupted one closes without a production to charge.
    spend.reserve_text(None, None, 0.2, purpose="studio test")
    with spend.get_connection() as conn, conn.cursor() as cur:
        cur.execute("UPDATE studio_spend_reservations SET created_at = NOW() - INTERVAL '2 hours'")
    assert spend.settle_interrupted(None) == 1
    monkeypatch.setenv(spend.MONTHLY_CAP_ENV, "0.01")
    with pytest.raises(spend.SpendRefused):
        asyncio.run(benchmark.run_benchmark(None))


def test_reservations_price_attachments_by_content() -> None:
    clip = "data:video/mp4;base64," + "QUJD" * 1_000_000
    plain = text_spend.reservation_usd("gemini", "gemini-4-carbon", "Look.")
    assert plain == pytest.approx(8192 * 20 / 1e6, abs=0.001)
    with_clip = text_spend.reservation_usd("gemini", "gemini-4-carbon", f"Look. {clip}")
    assert with_clip == pytest.approx(plain + 5000 * 4 / 1e6, abs=0.001)
    assert text_spend.reservation_usd("ollama", "local-model", "Look.") == 0


def test_a_model_without_a_price_costs_what_was_reserved() -> None:
    def call(provider: str, model: str) -> dict:
        return {
            "provider": provider,
            "model": model,
            "input_tokens": 1,
            "output_tokens": 1,
            "cached_input_tokens": 0,
            "cache_write_tokens": 0,
        }

    assert text_spend.billed_usd([call("gemini", "unheard-of")], 0.2) == 0.2
    assert text_spend.billed_usd([call("ollama", "local-model")], 0.2) == 0


@pytest.mark.parametrize(
    ("function", "key", "body", "expected"),
    [
        (
            "_call_gemini",
            "GEMINI_API_KEY",
            {
                "candidates": [{"content": {"parts": [{"text": "not json"}]}}],
                "usageMetadata": {
                    "promptTokenCount": 10,
                    "candidatesTokenCount": 5,
                    "thoughtsTokenCount": 7,
                    "cachedContentTokenCount": 2,
                },
            },
            (10, 12, 2),
        ),
        (
            "_call_openai",
            "OPENAI_API_KEY",
            {
                "output_text": "not json",
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": 12,
                    "input_tokens_details": {"cached_tokens": 2},
                },
            },
            (10, 12, 2),
        ),
        (
            "_call_anthropic",
            "ANTHROPIC_API_KEY",
            {
                "content": [{"type": "text", "text": "not json"}],
                "usage": {"input_tokens": 8, "output_tokens": 12, "cache_read_input_tokens": 2},
            },
            (8, 12, 2),
        ),
    ],
)
def test_every_provider_reports_tokens_of_unusable_replies(
    monkeypatch, function, key, body, expected
) -> None:
    async def post(*_args, **_kwargs):
        return httpx.Response(200, json=body)

    monkeypatch.setattr(delegation, key, "test-key")
    monkeypatch.setattr(delegation, "_post_with_retry", post)
    calls: list = []
    token = config.current_billed_usage.set(calls)
    try:
        asyncio.run(getattr(providers, function)("some-model", "Read.", call_context="test"))
    finally:
        config.current_billed_usage.reset(token)
    (call,) = calls
    assert (call["input_tokens"], call["output_tokens"], call["cached_input_tokens"]) == expected

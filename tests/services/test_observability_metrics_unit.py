"""Unit tests for the production-lifecycle, LLM, and auth observability metrics
added in fix/observability-critical-metrics."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (
    str(ROOT / "services" / "orchestrator"),
    str(ROOT / "services" / "api-gateway"),
):
    if _p not in sys.path:
        sys.path.insert(0, _p)

orchestrator_metrics = importlib.import_module("orchestrator.orchestrator_metrics")
llm_metrics = importlib.import_module("orchestrator.llm_delegation.metrics")
api_gateway_main = importlib.import_module("api_gateway.main")
gateway_http = importlib.import_module("api_gateway.http_middleware")


def _counter_value(counter, **labels) -> float:
    return counter.labels(**labels)._value.get()


def _gauge_value(gauge, **labels) -> float:
    return gauge.labels(
        **labels
    )._value.get()  # ---------------------------------------------------------------------------


# Production lifecycle metrics
# ---------------------------------------------------------------------------
def test_production_transition_increments_counter_and_timestamp() -> None:
    before = _counter_value(
        orchestrator_metrics.PRODUCTION_TRANSITIONS_TOTAL,
        from_status="draft",
        to_status="brief_locked",
    )
    orchestrator_metrics.PRODUCTION_LAST_TRANSITION_TIMESTAMP.set(0)
    orchestrator_metrics.record_production_transition(from_status="draft", to_status="brief_locked")
    after = _counter_value(
        orchestrator_metrics.PRODUCTION_TRANSITIONS_TOTAL,
        from_status="draft",
        to_status="brief_locked",
    )
    assert after == before + 1
    assert orchestrator_metrics.PRODUCTION_LAST_TRANSITION_TIMESTAMP._value.get() > 0


def test_production_outcomes_count_delivered_and_cancelled() -> None:
    for outcome, from_status in (("delivered", "in_review"), ("cancelled", "draft")):
        before = _counter_value(orchestrator_metrics.PRODUCTION_OUTCOMES_TOTAL, outcome=outcome)
        orchestrator_metrics.record_production_transition(
            from_status=from_status, to_status=outcome
        )
        after = _counter_value(orchestrator_metrics.PRODUCTION_OUTCOMES_TOTAL, outcome=outcome)
        assert after == before + 1


def test_production_self_loop_is_not_counted() -> None:
    before = _counter_value(
        orchestrator_metrics.PRODUCTION_TRANSITIONS_TOTAL,
        from_status="in_review",
        to_status="in_review",
    )
    orchestrator_metrics.record_production_transition(
        from_status="in_review", to_status="in_review"
    )
    orchestrator_metrics.record_production_transition(from_status="draft", to_status="")
    after = _counter_value(
        orchestrator_metrics.PRODUCTION_TRANSITIONS_TOTAL,
        from_status="in_review",
        to_status="in_review",
    )
    assert after == before


def test_active_productions_gauge_counts_open_statuses() -> None:
    orchestrator_metrics.set_active_productions(
        [
            {"status": "draft"},
            {"status": "in_production"},
            {"status": "in_production"},
            {"status": "delivered"},
            {"status": None},
        ]
    )
    assert _gauge_value(orchestrator_metrics.PRODUCTIONS_ACTIVE, status="draft") == 1
    assert _gauge_value(orchestrator_metrics.PRODUCTIONS_ACTIVE, status="in_production") == 2
    assert _gauge_value(orchestrator_metrics.PRODUCTIONS_ACTIVE, status="in_review") == 0
    orchestrator_metrics.set_active_productions([])
    assert _gauge_value(orchestrator_metrics.PRODUCTIONS_ACTIVE, status="in_production") == 0


def test_production_metrics_never_raise() -> None:
    orchestrator_metrics.set_active_productions([object()])  # type: ignore[list-item]
    orchestrator_metrics.record_production_transition(from_status=None, to_status="???")


# ---------------------------------------------------------------------------
# LLM metrics
# ---------------------------------------------------------------------------
def test_llm_request_counter_and_duration() -> None:
    before = _counter_value(
        llm_metrics.LLM_REQUESTS_TOTAL,
        provider="openai",
        model="gpt-5.5",
        agent_id="CEO",
        status="success",
    )
    llm_metrics.record_llm_request(
        provider="openai",
        model="gpt-5.5",
        agent_id="CEO",
        status="success",
        duration_seconds=1.23,
    )
    after = _counter_value(
        llm_metrics.LLM_REQUESTS_TOTAL,
        provider="openai",
        model="gpt-5.5",
        agent_id="CEO",
        status="success",
    )
    assert after == before + 1
    # Duration histogram observed at least one sample.
    assert (
        llm_metrics.LLM_REQUEST_DURATION_SECONDS.labels(
            provider="openai", model="gpt-5.5"
        )._sum.get()
        >= 1.23
    )


def test_llm_tokens_and_cost_recorded() -> None:
    prompt_before = _counter_value(
        llm_metrics.LLM_TOKENS_TOTAL,
        provider="openai",
        model="gpt-5.5",
        token_type="prompt",
    )
    completion_before = _counter_value(
        llm_metrics.LLM_TOKENS_TOTAL,
        provider="openai",
        model="gpt-5.5",
        token_type="completion",
    )
    cost_before = _counter_value(
        llm_metrics.LLM_ESTIMATED_COST_USD_TOTAL, provider="openai", model="gpt-5.5"
    )

    llm_metrics.record_llm_usage(
        provider="openai", model="gpt-5.5", input_tokens=1000, output_tokens=500
    )

    assert (
        _counter_value(
            llm_metrics.LLM_TOKENS_TOTAL,
            provider="openai",
            model="gpt-5.5",
            token_type="prompt",
        )
        == prompt_before + 1000
    )
    assert (
        _counter_value(
            llm_metrics.LLM_TOKENS_TOTAL,
            provider="openai",
            model="gpt-5.5",
            token_type="completion",
        )
        == completion_before + 500
    )
    # gpt-5.5 is in the pricing table → cost must increase.
    assert (
        _counter_value(llm_metrics.LLM_ESTIMATED_COST_USD_TOTAL, provider="openai", model="gpt-5.5")
        > cost_before
    )


def test_llm_usage_unknown_model_no_cost_no_raise() -> None:
    cost_before = _counter_value(
        llm_metrics.LLM_ESTIMATED_COST_USD_TOTAL,
        provider="openai",
        model="totally-unknown-model",
    )
    llm_metrics.record_llm_usage(
        provider="openai", model="totally-unknown-model", input_tokens=10, output_tokens=10
    )
    cost_after = _counter_value(
        llm_metrics.LLM_ESTIMATED_COST_USD_TOTAL,
        provider="openai",
        model="totally-unknown-model",
    )
    assert cost_after == cost_before


# ---------------------------------------------------------------------------
# Gateway auth-failure classification helpers
# ---------------------------------------------------------------------------
def test_auth_failure_classification_and_route_prefix() -> None:
    gw = gateway_http

    assert gw._classify_auth_failure_reason(403, "insufficient oidc role") == "insufficient_role"
    assert gw._classify_auth_failure_reason(401, "expired bearer token") == "expired_token"
    assert gw._classify_auth_failure_reason(401, "x-api-key header is required") == "missing_auth"
    assert gw._classify_auth_failure_reason(401, "invalid bearer token") == "invalid_key"

    assert gw._route_prefix("/v1/missions/abc/state") == "/v1/missions"
    assert gw._route_prefix("/health") == "/health"
    assert gw._route_prefix("/") == "/"


def test_auth_failure_handler_increments_on_401_and_403(monkeypatch) -> None:
    from fastapi import HTTPException
    from fastapi.testclient import TestClient

    gw = api_gateway_main
    # The two routes below belong to this test only.
    monkeypatch.setattr(gw.app.router, "routes", list(gw.app.router.routes))

    @gw.app.get("/v1/__metrics_authtest__")
    def _raise_401():
        raise HTTPException(status_code=401, detail="authorization bearer token is required")

    @gw.app.get("/v1/__metrics_roletest__")
    def _raise_403():
        raise HTTPException(status_code=403, detail="insufficient oidc role for endpoint")

    client = TestClient(gw.app, raise_server_exceptions=False)

    missing_before = gateway_http.gateway_metrics.AUTH_FAILURES_TOTAL.labels(
        reason="missing_auth", route_prefix="/v1/__metrics_authtest__"
    )._value.get()
    role_before = gateway_http.gateway_metrics.AUTH_FAILURES_TOTAL.labels(
        reason="insufficient_role", route_prefix="/v1/__metrics_roletest__"
    )._value.get()

    r401 = client.get("/v1/__metrics_authtest__")
    r403 = client.get("/v1/__metrics_roletest__")

    # Response behavior is unchanged.
    assert r401.status_code == 401
    assert r401.json() == {"detail": "authorization bearer token is required"}
    assert r403.status_code == 403

    assert (
        gateway_http.gateway_metrics.AUTH_FAILURES_TOTAL.labels(
            reason="missing_auth", route_prefix="/v1/__metrics_authtest__"
        )._value.get()
        == missing_before + 1
    )
    assert (
        gateway_http.gateway_metrics.AUTH_FAILURES_TOTAL.labels(
            reason="insufficient_role", route_prefix="/v1/__metrics_roletest__"
        )._value.get()
        == role_before + 1
    )

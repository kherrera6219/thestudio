"""Prometheus metrics for text model calls: requests, latency, tokens and cost.

``providers._call_provider`` records each request, ``config.note_billed_usage`` its tokens.
Recording never raises: a metric must not stop a production.
"""

from __future__ import annotations

import logging
from typing import Any

from prometheus_client import REGISTRY, Counter, Histogram

from ..llm_pricing import estimate_cost_with_cache_breakdown

LOGGER = logging.getLogger(__name__)


def _get_metric(name: str) -> Any | None:
    """The metric of this name when it is there already, of whatever kind it is."""
    return REGISTRY._names_to_collectors.get(name)


LLM_REQUESTS_TOTAL = _get_metric("factory_llm_requests_total") or Counter(
    "factory_llm_requests_total",
    "Total LLM API requests",
    ("provider", "model", "agent_id", "status"),  # success | error | timeout | rate_limited
)

LLM_REQUEST_DURATION_SECONDS = _get_metric("factory_llm_request_duration_seconds") or Histogram(
    "factory_llm_request_duration_seconds",
    "LLM API request duration",
    ("provider", "model"),
    buckets=(0.5, 1, 2, 5, 10, 30, 60, 120),
)

LLM_TOKENS_TOTAL = _get_metric("factory_llm_tokens_total") or Counter(
    "factory_llm_tokens_total",
    "Total LLM tokens used",
    ("provider", "model", "token_type"),  # prompt | completion
)

LLM_ESTIMATED_COST_USD_TOTAL = _get_metric("factory_llm_estimated_cost_usd_total") or Counter(
    "factory_llm_estimated_cost_usd_total",
    "Estimated total LLM cost in USD",
    ("provider", "model"),
)


def record_llm_request(
    *,
    provider: str,
    model: str,
    agent_id: str,
    status: str,
    duration_seconds: float | None = None,
) -> None:
    """Record one LLM request outcome and (optionally) its latency. Never raises."""
    try:
        LLM_REQUESTS_TOTAL.labels(
            provider=provider or "unknown",
            model=model or "unknown",
            agent_id=agent_id or "unknown",
            status=status,
        ).inc()
        if duration_seconds is not None:
            LLM_REQUEST_DURATION_SECONDS.labels(
                provider=provider or "unknown", model=model or "unknown"
            ).observe(max(0.0, duration_seconds))
    except Exception:
        LOGGER.warning("failed to record llm request metric", exc_info=True)


def record_llm_usage(
    *,
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    cached_input_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> None:
    """Record token counts and estimated cost for one LLM call. Never raises."""
    try:
        prov = provider or "unknown"
        mod = model or "unknown"
        if input_tokens:
            LLM_TOKENS_TOTAL.labels(provider=prov, model=mod, token_type="prompt").inc(input_tokens)
        if output_tokens:
            LLM_TOKENS_TOTAL.labels(provider=prov, model=mod, token_type="completion").inc(
                output_tokens
            )

        cost = estimate_cost_with_cache_breakdown(
            provider,
            model,
            input_tokens,
            output_tokens,
            cached_input_tokens=cached_input_tokens,
            cache_write_tokens=cache_write_tokens,
        )["cost_usd"]
        if cost:
            LLM_ESTIMATED_COST_USD_TOTAL.labels(provider=prov, model=mod).inc(cost)
    except Exception:
        LOGGER.warning("failed to record llm usage metric", exc_info=True)

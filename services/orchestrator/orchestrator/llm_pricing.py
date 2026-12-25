"""What text models cost: the price list, and the cost of one call.

The spending caps (``studio_text_spend``) and the ``factory_llm_*`` metrics use it. A model
that is not on the list has no known price. Update the list when a provider changes its
rates.
"""

from __future__ import annotations

from typing import Any

# ---------------------------------------------------------------------------
# Pricing table — USD per 1 000 tokens (input, output)
# Update when providers publish new rates.
# ---------------------------------------------------------------------------
_PRICING: dict[str, dict[str, tuple[float, float]]] = {
    "openai": {
        "gpt-6.3-astra": (0.010, 0.030),  # T1 Flagship — $10.00/$30.00 per 1M
        "gpt-6.2-sol": (0.005, 0.015),  # T2 Advanced — $5.00/$15.00 per 1M
        "gpt-6.1-terra": (0.0025, 0.010),  # T3 Production — $2.50/$10.00 per 1M
        "gpt-6.1-terrea": (0.0025, 0.010),  # Legacy alias for gpt-6.1-terra
        "gpt-6-luna": (0.0005, 0.002),  # T4 Economy — $0.50/$2.00 per 1M
        "gpt-5.6": (0.005, 0.015),
        "gpt-5.5": (0.005, 0.015),
        "gpt-5.3-codex": (0.010, 0.030),
        "gpt-4o": (0.0025, 0.010),
        "gpt-4o-mini": (0.000150, 0.000600),
        "o3": (0.010, 0.040),
        "o4-mini": (0.0011, 0.0044),
        "text-embedding-3-large": (0.00013, 0.0),
        "text-embedding-3-small": (0.00002, 0.0),
    },
    "anthropic": {
        "claude-fable-5-2": (0.015, 0.075),  # T1 Flagship — $15.00/$75.00 per 1M
        "claude-opus-5-5": (0.010, 0.050),  # T2 Advanced — $10.00/$50.00 per 1M
        "claude-ops-5.5": (0.010, 0.050),  # Compatibility alias
        "claude-opus-5.5": (0.010, 0.050),  # Compatibility alias
        "claude-sonnet-5-5": (0.003, 0.015),  # T3 Production — $3.00/$15.00 per 1M
        "claude-haiku-5-5": (0.0008, 0.004),  # T4 Economy — $0.80/$4.00 per 1M
        "claude-opus-4-8": (0.015, 0.075),
        "claude-opus-4-7": (0.015, 0.075),
        "claude-sonnet-4-6": (0.003, 0.015),
        "claude-haiku-4-5": (0.00025, 0.00125),
    },
    "gemini": {
        "gemini-4-carbon": (0.004, 0.020),  # T1 Flagship — $4.00/$20.00 per 1M
        "gemini-4-neon": (0.003, 0.015),  # T2 Advanced — $3.00/$15.00 per 1M
        "gemini-helium": (0.0015, 0.0075),  # Economy — $1.50/$7.50 per 1M
        "gemini-4-helium": (0.0015, 0.0075),  # An old spelling of gemini-helium
        "gemini-4-hydrogen": (0.0015, 0.0075),  # Before Helium — $1.50/$7.50 per 1M
        "gemini-4-argon": (0.00075, 0.00375),  # kept for legacy recorded events
        "gemini-3.8-flash": (0.00075, 0.00375),
        "gemini-3.7-flash": (0.00075, 0.00375),  # superseded 2026-09-27; kept for recorded events
        "gemini-3.6-flash": (0.00075, 0.00375),  # intro price aligned with 3.7 through 2026-12-31
        "gemini-3.5-flash": (0.00150, 0.009),  # GA May 2026 — $1.50/$9.00 per 1M
        "gemini-3.1-pro-preview": (0.00200, 0.012),  # $2.00/$12.00 per 1M (≤200K ctx)
        "gemini-3.1-flash-lite": (0.000075, 0.0003),  # kept for legacy recorded events
        "gemini-embedding-2": (0.000025, 0.0),
        "gemini-embedding-001": (0.000025, 0.0),
    },
}

# Prompt-cache rate multipliers relative to standard input rate:
#   (cache_read_multiplier, cache_write_multiplier)
_CACHE_MULTIPLIERS: dict[str, tuple[float, float]] = {
    "gemini": (0.05, 1.0),  # 95% discount on cached reads
    "openai": (0.50, 1.0),  # 50% discount on cached reads
    "anthropic": (0.10, 1.25),  # 90% discount on cached reads, 1.25x on cache writes
}


def _lookup_rate(provider: str, model: str) -> tuple[float, float] | None:
    rates = _PRICING.get(provider.lower(), {})
    if model in rates:
        return rates[model]
    for key, rate in rates.items():
        if model.startswith(key) or key.startswith(model):
            return rate
    return None


def estimate_cost_with_cache_breakdown(
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    *,
    cached_input_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> dict[str, Any]:
    """Compute cache-aware cost, uncached baseline cost, and savings in USD."""
    rate = _lookup_rate(provider, model)
    if rate is None:
        return {
            "cost_usd": None,
            "uncached_cost_usd": None,
            "cache_savings_usd": 0.0,
            "pricing_known": False,
        }
    input_rate, output_rate = rate
    norm_provider = provider.strip().lower()
    read_mult, write_mult = _CACHE_MULTIPLIERS.get(norm_provider, (1.0, 1.0))
    inp = max(0, int(input_tokens or 0))
    out = max(0, int(output_tokens or 0))
    cached_read = max(0, int(cached_input_tokens or 0))
    cache_write = max(0, int(cache_write_tokens or 0))

    if norm_provider == "anthropic":
        # Anthropic reports input_tokens as uncached base input; cached reads
        # and cache writes are reported separately and are additive.
        cost = (
            inp * input_rate
            + cached_read * input_rate * read_mult
            + cache_write * input_rate * write_mult
            + out * output_rate
        ) / 1000.0
        uncached_cost = (
            (inp + cached_read + cache_write) * input_rate + out * output_rate
        ) / 1000.0
    else:
        # Gemini and OpenAI report cached tokens as a subset of input_tokens.
        effective_cached = min(cached_read, inp)
        uncached_in = max(0, inp - effective_cached)
        cost = (
            uncached_in * input_rate
            + effective_cached * input_rate * read_mult
            + cache_write * input_rate * write_mult
            + out * output_rate
        ) / 1000.0
        uncached_cost = (inp * input_rate + out * output_rate) / 1000.0

    savings = max(0.0, uncached_cost - cost)
    return {
        "cost_usd": round(cost, 8),
        "uncached_cost_usd": round(uncached_cost, 8),
        "cache_savings_usd": round(savings, 8),
        "pricing_known": True,
    }


def _estimate_cost(
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    *,
    cached_input_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> tuple[float | None, bool]:
    """Return (cost_usd, pricing_known)."""
    breakdown = estimate_cost_with_cache_breakdown(
        provider,
        model,
        input_tokens,
        output_tokens,
        cached_input_tokens=cached_input_tokens,
        cache_write_tokens=cache_write_tokens,
    )
    return breakdown["cost_usd"], bool(breakdown["pricing_known"])


def estimate_call_cost_usd(
    *,
    provider: str,
    model: str,
    prompt: str,
    max_tokens: int | None = None,
) -> float:
    """Conservatively estimate call cost before dispatch for budget reservation."""
    approx_input = max(1, len(prompt or "") // 4)
    approx_output = max(1, int(max_tokens)) if max_tokens is not None else 4096
    cost, pricing_known = _estimate_cost(provider, model, approx_input, approx_output)
    if pricing_known and cost is not None:
        return float(cost)
    return 0.02

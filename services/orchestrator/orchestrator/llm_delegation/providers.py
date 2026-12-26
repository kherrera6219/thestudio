"""Which model answers a call: checks on the prompt, the circuit breaker and the fallback."""

from __future__ import annotations

import logging
import time
from typing import Any, cast

from shared_runtime import config
from shared_runtime.pii_guard import redact_pii
from shared_runtime.prompt_guard import check_prompt

from .. import sample_mode
from ..llm_safety import check_outbound_prompt, sanitize_outbound_prompt
from .agents import _system_prompt_for_agent
from .config import (
    LLM_SAFETY_BLOCK_ENABLED,
    PROMPT_GUARD_BLOCK_ENABLED,
    PROMPT_GUARD_BLOCK_LEVEL,
    current_agent_id,
    current_route,
)
from .health import (
    _record_provider_health,
    is_circuit_open,
    record_failure,
    record_quota_exhausted,
    record_success,
)
from .metrics import record_llm_request
from .transport import _LAST_QUOTA_EXHAUSTED, _LAST_REPLY_TRUNCATED, _pkg

LOGGER = logging.getLogger(__name__)

# Ordered severity for prompt-injection risk levels (OWASP LLM01).
_PROMPT_RISK_PRIORITY = {"low": 1, "medium": 2, "high": 3, "critical": 4}

_LOGGABLE_PROVIDERS: dict[str, str] = {
    "anthropic": "anthropic",
    "gemini": "gemini",
    "openai": "openai",
    "chatgpt": "chatgpt",
    "ollama": "ollama",
    "vllm": "vllm",
    "local": "local",
    "sample": "sample",
}


def _safe_provider_log_name(provider: str) -> str:
    """Map provider names to static log-safe literals (CodeQL clear-text guard)."""
    return _LOGGABLE_PROVIDERS.get(str(provider or "").strip().lower(), "unknown")


def check_user_input(text: str, call_context: str) -> bool:
    """OWASP LLM01 — scan a *user-supplied* fragment for prompt injection.

    Returns True when the fragment is safe to embed in an outbound prompt, and
    False when it should be blocked. Apply this to untrusted free-text
    (mission/operator description, file content, chat messages) BEFORE it is
    interpolated into a prompt — never to system-authored prompt scaffolding,
    which legitimately contains agent IDs and instruction phrasing.

    Blocking is governed by ``PROMPT_GUARD_BLOCK_ENABLED`` and
    ``PROMPT_GUARD_BLOCK_LEVEL``; below the threshold the hit is logged only.
    """
    if not text:
        return True
    result = check_prompt(text)
    if not result.is_suspicious:
        return True
    LOGGER.warning("prompt injection detected [%s]: %s", call_context, result.summary)
    block_threshold = _PROMPT_RISK_PRIORITY.get(PROMPT_GUARD_BLOCK_LEVEL, 3)
    detected = _PROMPT_RISK_PRIORITY.get(result.risk_level, 0)
    return not (PROMPT_GUARD_BLOCK_ENABLED and detected >= block_threshold)


_BACKENDS = {
    "anthropic": "_call_anthropic",
    "gemini": "_call_gemini",
    "openai": "_call_openai",
    "chatgpt": "_call_openai",
    "ollama": "_call_ollama",
    "vllm": "_call_ollama",
    "local": "_call_ollama",
    "sample": "_call_sample",
}


async def _call_provider(
    *,
    provider: str,
    model: str,
    prompt: str,
    call_context: str,
    system_prompt: str | None = None,
) -> dict[str, Any] | None:
    """Call one provider and record how it went."""
    normalized = provider.strip().lower()
    if normalized not in _BACKENDS:
        raise ValueError(f"Unsupported LLM provider: {provider}")
    if (normalized == sample_mode.SAMPLE) != sample_mode.active():
        # Scripted answers never pass for a model's, and sample mode never calls a model.
        raise sample_mode.MixedModes(
            f"{normalized} cannot answer while sample mode is "
            + ("on" if sample_mode.active() else "off")
        )
    backend = getattr(_pkg(), _BACKENDS[normalized])
    started = time.perf_counter()
    result: dict[str, Any] | None = None
    route = current_route.set((normalized, model))
    try:
        result = cast(
            "dict[str, Any] | None",
            await backend(model, prompt, call_context=call_context, system_prompt=system_prompt),
        )
        return result
    finally:
        current_route.reset(route)
        elapsed_seconds = time.perf_counter() - started
        answered = isinstance(result, dict)
        try:
            _record_provider_health(
                provider=normalized,
                model=model,
                latency_ms=elapsed_seconds * 1000,
                success=answered,
            )
        except Exception:
            LOGGER.warning("failed to record provider health telemetry", exc_info=True)
        record_llm_request(
            provider=normalized,
            model=model,
            agent_id=current_agent_id.get() or "unknown",
            status="success" if answered else "error",
            duration_seconds=elapsed_seconds,
        )


async def _call_route(
    *, provider: str, model: str, prompt: str, call_context: str, system_prompt: str | None
) -> dict[str, Any] | None:
    """Call one provider unless its circuit is open, and tell the breaker the outcome."""
    if is_circuit_open(provider):
        LOGGER.warning(
            "%s skipping provider %s: circuit breaker open",
            call_context,
            _safe_provider_log_name(provider),
        )
        return None
    _LAST_QUOTA_EXHAUSTED.set("")
    _LAST_REPLY_TRUNCATED.set(False)
    parsed = await _pkg()._call_provider(
        provider=provider,
        model=model,
        prompt=prompt,
        call_context=call_context,
        system_prompt=system_prompt,
    )
    if isinstance(parsed, dict):
        record_success(provider)
        return cast("dict[str, Any]", parsed)
    if quota_reason := _LAST_QUOTA_EXHAUSTED.get():
        record_quota_exhausted(provider, quota_reason)
    elif _LAST_REPLY_TRUNCATED.get():
        LOGGER.warning(
            "%s reply was cut off at the model's output limit; not counted as a provider failure",
            call_context,
        )
    else:
        record_failure(provider)
    return None


def _fallback_route(recommendation: dict[str, Any], provider: str, model: str) -> tuple[str, str]:
    """The provider and model to try next, or two empty strings."""
    fallback_provider = str(recommendation.get("fallback_provider", "")).strip().lower()
    fallback_model = str(recommendation.get("fallback_model", "")).strip()
    if not fallback_provider or not fallback_model:
        return "", ""
    if (fallback_provider, fallback_model) == (provider, model):
        return "", ""
    # A provider pinned with LLM_PROVIDER is the only one set up on purpose. Another one
    # would fail too, and its failures would open the breaker for everyone.
    pinned = config.choice("LLM_PROVIDER")
    if pinned not in {"", "auto", fallback_provider}:
        return "", ""
    return fallback_provider, fallback_model


async def _call_with_recommendation(
    *,
    recommendation: dict[str, Any],
    prompt: str,
    call_context: str,
    system_prompt: str | None = None,
) -> tuple[dict[str, Any] | None, str, str, str]:
    """Clean the prompt, then ask the recommended model and, failing that, its fallback.

    Every model call passes here, so this is where personal data is removed. Returns the
    answer (or None), the provider and model, and which route answered.
    """
    provider = str(recommendation.get("provider", "gemini")).strip().lower()
    model = str(recommendation.get("model", "gemini-4-neon")).strip()

    redacted_prompt, pii_matches = redact_pii(prompt)
    if pii_matches:
        LOGGER.info(
            "PII redaction active for %s: %d matches scrubbed", call_context, len(pii_matches)
        )
        prompt = redacted_prompt

    violations = check_outbound_prompt(prompt, call_context)
    if violations:
        LOGGER.warning("LLM safety outbound violations [%s]: %s", call_context, violations)
        if LLM_SAFETY_BLOCK_ENABLED:
            return None, provider, model, "blocked_safety"
        prompt = sanitize_outbound_prompt(prompt)

    parsed = await _call_route(
        provider=provider,
        model=model,
        prompt=prompt,
        call_context=call_context,
        system_prompt=system_prompt,
    )
    if parsed is not None:
        return parsed, provider, model, "primary"

    fallback_provider, fallback_model = _fallback_route(recommendation, provider, model)
    if fallback_provider:
        parsed = await _call_route(
            provider=fallback_provider,
            model=fallback_model,
            prompt=prompt,
            call_context=f"{call_context} (fallback)",
            system_prompt=system_prompt,
        )
        if parsed is not None:
            return parsed, fallback_provider, fallback_model, "fallback"
    return None, provider, model, "primary"


async def _call_with_agent_system(
    *,
    recommendation: dict[str, Any],
    prompt: str,
    call_context: str,
    agent_id: str,
) -> tuple[dict[str, Any] | None, str, str, str]:
    """Ask as one of the studio's roles: its persona goes along as the system prompt."""
    token = current_agent_id.set(agent_id)
    try:
        return await _call_with_recommendation(
            recommendation=recommendation,
            prompt=prompt,
            call_context=call_context,
            system_prompt=_system_prompt_for_agent(agent_id),
        )
    finally:
        current_agent_id.reset(token)

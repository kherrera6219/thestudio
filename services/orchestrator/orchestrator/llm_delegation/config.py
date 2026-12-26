from __future__ import annotations

import os
from contextvars import ContextVar
from typing import Any

import httpx

LLM_SAFETY_BLOCK_ENABLED = os.getenv("LLM_SAFETY_BLOCK_ENABLED", "false").strip().lower() in {
    "1",
    "true",
    "yes",
}

# OWASP LLM01 (Prompt Injection) defense. When enabled, prompts whose injection
# risk meets PROMPT_GUARD_BLOCK_LEVEL are blocked before reaching any provider;
# otherwise the detection is logged and the call proceeds. Default: enabled.
PROMPT_GUARD_BLOCK_ENABLED = os.getenv("PROMPT_GUARD_BLOCK_ENABLED", "true").strip().lower() in {
    "1",
    "true",
    "yes",
}
# Minimum risk level (low < medium < high < critical) that triggers a block.
PROMPT_GUARD_BLOCK_LEVEL = os.getenv("PROMPT_GUARD_BLOCK_LEVEL", "high").strip().lower()

# Lets a Gemini call look facts up instead of inventing them. A step asks for it with
# current_grounding_enabled; this switch turns it off everywhere.
GEMINI_GROUNDING_ENABLED = os.getenv("GEMINI_GROUNDING_ENABLED", "true").strip().lower() in {
    "1",
    "true",
    "yes",
}

current_agent_id: ContextVar[str | None] = ContextVar("current_agent_id", default=None)
current_vault_secrets: ContextVar[dict[str, str] | None] = ContextVar(
    "current_vault_secrets",
    default=None,
)
# On only for the calls that look facts up. Every other role works from what it is given,
# so text from the web cannot reach it.
current_grounding_enabled: ContextVar[bool] = ContextVar(
    "current_grounding_enabled",
    default=False,
)
# Collects what each answered call billed, whether or not its reply could be used, and the
# calls whose answer was lost (``note_unanswered_call``). The
# studio's text spending sets a list here; None means nobody is counting.
current_billed_usage: ContextVar[list[dict[str, Any]] | None] = ContextVar(
    "current_billed_usage", default=None
)


# The provider and model being asked, for a call that never says what it used.
current_route: ContextVar[tuple[str, str]] = ContextVar("llm_current_route", default=("", ""))


def note_unanswered_call() -> None:
    """Report a request that was sent and whose answer was lost: it may still be billed."""
    calls = current_billed_usage.get()
    if calls is not None:
        provider, model = current_route.get()
        calls.append({"provider": provider, "model": model, "unanswered": True})


def note_billed_usage(
    provider: str,
    model: str,
    input_tokens: Any,
    output_tokens: Any,
    *,
    cached_input_tokens: Any = 0,
    cache_write_tokens: Any = 0,
) -> None:
    """Report one answered call's tokens; ``output_tokens`` includes thinking."""
    from .metrics import record_llm_usage

    record_llm_usage(
        provider=provider,
        model=model,
        input_tokens=int(input_tokens or 0),
        output_tokens=int(output_tokens or 0),
        cached_input_tokens=int(cached_input_tokens or 0),
        cache_write_tokens=int(cache_write_tokens or 0),
    )
    calls = current_billed_usage.get()
    if calls is not None:
        calls.append(
            {
                "provider": provider,
                "model": model,
                "input_tokens": int(input_tokens or 0),
                "output_tokens": int(output_tokens or 0),
                "cached_input_tokens": int(cached_input_tokens or 0),
                "cache_write_tokens": int(cache_write_tokens or 0),
            }
        )


OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
OPENAI_TIMEOUT_SECONDS = float(os.getenv("OPENAI_TIMEOUT_SECONDS", "180"))

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
OLLAMA_TIMEOUT_SECONDS = float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "60"))

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
ANTHROPIC_BASE_URL = os.getenv("ANTHROPIC_BASE_URL", "https://api.anthropic.com/v1").rstrip("/")
ANTHROPIC_TIMEOUT_SECONDS = float(os.getenv("ANTHROPIC_TIMEOUT_SECONDS", "180"))
ANTHROPIC_VERSION = os.getenv("ANTHROPIC_VERSION", "2023-06-01").strip()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_BASE_URL = os.getenv(
    "GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta"
).rstrip("/")
GEMINI_TIMEOUT_SECONDS = float(os.getenv("GEMINI_TIMEOUT_SECONDS", "180"))
# Gemini 3.5+ thinking level: minimal | low | medium | high (default: high).
# Replaces the old integer thinking_budget used in Gemini 2.x/3.0.
_GEMINI_THINKING_LEVEL = os.getenv("GEMINI_THINKING_LEVEL", "high").strip().lower()
_GEMINI_VALID_THINKING_LEVELS = {"minimal", "low", "medium", "high"}
if _GEMINI_THINKING_LEVEL not in _GEMINI_VALID_THINKING_LEVELS:
    _GEMINI_THINKING_LEVEL = "high"
_PROVIDER_HEALTH_WINDOW_SECONDS = 300.0
_PROVIDER_HEALTH_MAX_SAMPLES = 200

_LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "3"))
_LLM_RETRY_BASE_SECONDS = float(os.getenv("LLM_RETRY_BASE_SECONDS", "1.0"))
# No new attempt starts later than this after the first one did.
_LLM_RETRY_BUDGET_SECONDS = float(os.getenv("LLM_RETRY_BUDGET_SECONDS", "120"))

_RETRYABLE_HTTP_ERRORS = (
    httpx.TimeoutException,
    httpx.ConnectError,
    httpx.RemoteProtocolError,
)

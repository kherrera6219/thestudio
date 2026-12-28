from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

import httpx

from shared_runtime import config as settings
from shared_runtime import flags

LLM_SAFETY_BLOCK_ENABLED = flags.is_on("LLM_SAFETY_BLOCK_ENABLED")

# OWASP LLM01 (Prompt Injection) defense. When enabled, prompts whose injection
# risk meets PROMPT_GUARD_BLOCK_LEVEL are blocked before reaching any provider;
# otherwise the detection is logged and the call proceeds. Default: enabled.
PROMPT_GUARD_BLOCK_ENABLED = settings.flag("PROMPT_GUARD_BLOCK_ENABLED")
# Minimum risk level (low < medium < high < critical) that triggers a block.
PROMPT_GUARD_BLOCK_LEVEL = settings.choice("PROMPT_GUARD_BLOCK_LEVEL")

# Lets a Gemini call look facts up instead of inventing them. A step asks for it with
# current_grounding_enabled; this switch turns it off everywhere.
GEMINI_GROUNDING_ENABLED = settings.flag("GEMINI_GROUNDING_ENABLED")

current_agent_id: ContextVar[str | None] = ContextVar("current_agent_id", default=None)
current_vault_secrets: ContextVar[dict[str, str] | None] = ContextVar(
    "current_vault_secrets",
    default=None,
)
# How long Gemini thinks in the calls of one step; empty for the setting.
current_thinking_level: ContextVar[str] = ContextVar("current_thinking_level", default="")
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


@contextmanager
def thinking(level: str) -> Iterator[None]:
    """Let Gemini think this long (minimal, low, medium or high) in the calls made here."""
    token = current_thinking_level.set(level)
    try:
        yield
    finally:
        current_thinking_level.reset(token)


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


OPENAI_API_KEY = settings.text("OPENAI_API_KEY")
OPENAI_BASE_URL = settings.text("OPENAI_BASE_URL").rstrip("/")
OPENAI_TIMEOUT_SECONDS = settings.number("OPENAI_TIMEOUT_SECONDS")

OLLAMA_BASE_URL = settings.text("OLLAMA_BASE_URL").rstrip("/")
OLLAMA_TIMEOUT_SECONDS = settings.number("OLLAMA_TIMEOUT_SECONDS")

ANTHROPIC_API_KEY = settings.text("ANTHROPIC_API_KEY")
ANTHROPIC_BASE_URL = settings.text("ANTHROPIC_BASE_URL").rstrip("/")
ANTHROPIC_TIMEOUT_SECONDS = settings.number("ANTHROPIC_TIMEOUT_SECONDS")
ANTHROPIC_VERSION = settings.text("ANTHROPIC_VERSION")

GEMINI_API_KEY = settings.text("GEMINI_API_KEY")
GEMINI_BASE_URL = settings.text("GEMINI_BASE_URL").rstrip("/")
GEMINI_TIMEOUT_SECONDS = settings.number("GEMINI_TIMEOUT_SECONDS")
# Gemini 3.5+ thinking level: minimal | low | medium | high (default: high).
# Replaces the old integer thinking_budget used in Gemini 2.x/3.0.
_GEMINI_THINKING_LEVEL = settings.choice("GEMINI_THINKING_LEVEL")
_PROVIDER_HEALTH_WINDOW_SECONDS = 300.0
_PROVIDER_HEALTH_MAX_SAMPLES = 200

_LLM_MAX_RETRIES = settings.integer("LLM_MAX_RETRIES")
_LLM_RETRY_BASE_SECONDS = settings.number("LLM_RETRY_BASE_SECONDS")
# No new attempt starts later than this after the first one did.
_LLM_RETRY_BUDGET_SECONDS = settings.number("LLM_RETRY_BUDGET_SECONDS")

_RETRYABLE_HTTP_ERRORS = (
    httpx.TimeoutException,
    httpx.ConnectError,
    httpx.RemoteProtocolError,
)

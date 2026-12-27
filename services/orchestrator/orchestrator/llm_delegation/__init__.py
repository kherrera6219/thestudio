"""Text model calls: which model a role uses, how it is asked and what comes back.

- ``providers``: checks on the prompt, the circuit breaker, the main and fallback model.
- ``openai_api``, ``anthropic_api``, ``gemini_api``, ``ollama_api``: one call each.
- ``sample_api``: the scripted answers of sample mode, which call nobody.
- ``transport``: the request itself, its retries, and refusals for lack of credit.
- ``agents``: each role's persona and recommended model.
- ``config``: settings from the environment, and what holds for one request (keys, role).
- ``health``: recent results per provider and the circuit breaker.
- ``text``: reading the answer out of a reply.
- ``metrics``: Prometheus counters.

The studio asks through ``_call_with_agent_system``.
"""

from __future__ import annotations

# Re-exported transport modules so that tests which patch
# ``llm_delegation.httpx`` / ``llm_delegation.asyncio`` reach the live call
# sites in ``transport`` (which resolves them through the package).
import asyncio

import httpx

from .agents import (
    DEFAULT_AGENT_ID,
    _agent_recommendation,
    _resolve_agent,
    _system_prompt_for_agent,
)
from .anthropic_api import _call_anthropic
from .capabilities import (
    ModelCapabilities,
    confirm_capabilities_from_preflight,
    get_model_capabilities,
    list_model_capabilities,
    reset_preflight_confirmations,
)
from .config import (
    _LLM_MAX_RETRIES,
    _LLM_RETRY_BASE_SECONDS,
    _LLM_RETRY_BUDGET_SECONDS,
    ANTHROPIC_API_KEY,
    ANTHROPIC_BASE_URL,
    ANTHROPIC_TIMEOUT_SECONDS,
    ANTHROPIC_VERSION,
    GEMINI_API_KEY,
    GEMINI_BASE_URL,
    GEMINI_TIMEOUT_SECONDS,
    LLM_SAFETY_BLOCK_ENABLED,
    OLLAMA_BASE_URL,
    OLLAMA_TIMEOUT_SECONDS,
    OPENAI_API_KEY,
    OPENAI_BASE_URL,
    OPENAI_TIMEOUT_SECONDS,
    PROMPT_GUARD_BLOCK_ENABLED,
    PROMPT_GUARD_BLOCK_LEVEL,
    current_agent_id,
    current_vault_secrets,
)
from .gemini_api import _call_gemini
from .health import (
    CIRCUIT_OPEN_SECONDS,
    CIRCUIT_OPEN_THRESHOLD,
    _provider_health_samples,
    _record_provider_health,
    get_circuit_state,
    get_provider_health_summary,
    is_circuit_open,
    record_failure,
    record_success,
    reset_circuit_breakers,
)
from .ollama_api import _call_ollama
from .openai_api import _call_openai
from .providers import (
    _call_provider,
    _call_with_agent_system,
    _call_with_recommendation,
    check_user_input,
)
from .sample_api import _call_sample
from .text import (
    _clean_text,
    _extract_anthropic_text,
    _extract_decision_payload,
    _extract_gemini_text,
    _extract_openai_text,
)
from .transport import _post_with_retry

__all__ = [
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_TIMEOUT_SECONDS",
    "ANTHROPIC_VERSION",
    "CIRCUIT_OPEN_SECONDS",
    "CIRCUIT_OPEN_THRESHOLD",
    "DEFAULT_AGENT_ID",
    "GEMINI_API_KEY",
    "GEMINI_BASE_URL",
    "GEMINI_TIMEOUT_SECONDS",
    "LLM_SAFETY_BLOCK_ENABLED",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "OPENAI_TIMEOUT_SECONDS",
    "PROMPT_GUARD_BLOCK_ENABLED",
    "PROMPT_GUARD_BLOCK_LEVEL",
    "ModelCapabilities",
    "check_user_input",
    "confirm_capabilities_from_preflight",
    "current_agent_id",
    "current_vault_secrets",
    "get_circuit_state",
    "get_model_capabilities",
    "get_provider_health_summary",
    "is_circuit_open",
    "list_model_capabilities",
    "record_failure",
    "record_success",
    "reset_circuit_breakers",
    "reset_preflight_confirmations",
]

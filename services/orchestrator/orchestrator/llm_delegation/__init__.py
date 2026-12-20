"""
llm_delegation — LLM provider delegation package.

This package was split out of the former 3,493-line ``llm_delegation.py``
monolith (issue #186).  The public API is re-exported here so that existing
``from orchestrator.llm_delegation import ...`` imports continue to resolve
unchanged.

Module map
----------
- ``config``     : environment-derived provider settings, ContextVars
                   (``current_mission_id`` / ``current_settings`` /
                   ``current_agent_id``), retry constants, token-usage
                   recording, and the shared agent-id validation sets.
- ``text``       : prompt-safety text scrubbing, JSON/decision extraction,
                   provider-response text extraction, and small formatting
                   helpers shared across prompts and fallbacks.
- ``health``     : provider health-sample ring buffer and the
                   ``get_provider_health_summary`` telemetry view.
- ``agents``     : agent persona resolution and per-agent LLM recommendations.
- ``providers``  : HTTP transport with retry/backoff and the per-provider
                   (OpenAI / Anthropic / Gemini) call + fallback chain.

theStudio build-out PR 10 removed the software-factory prompt builders, normalizers,
fallbacks and ``generate_*`` entry points; the studio calls agents through
``providers._call_with_agent_system``.
"""
from __future__ import annotations

# Re-exported transport modules so that tests which patch
# ``llm_delegation.httpx`` / ``llm_delegation.asyncio`` reach the live call
# sites in ``providers`` (which resolve them through the package — issue #186).
import asyncio  # noqa: F401

import httpx  # noqa: F401

from ..mission_flow import CEO_AGENT_ID
from .adapters import (
    AnthropicAdapter,
    AssistantTurn,
    Citation,
    GeminiAdapter,
    OllamaAdapter,
    OpenAIAdapter,
    ProviderAdapter,
    ServerToolUse,
    TokenUsage,
    ToolCall,
    ToolDefinition,
    get_provider_adapter,
)
from .agents import (
    _agent_recommendation,
    _ceo_recommendation,
    _pm_recommendation,
    _resolve_agent,
    _system_prompt_for_agent,
)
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
    _PROMPT_CONTEXT_MAX_BYTES,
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
    _record_usage_event,
    current_agent_id,
    current_mission_id,
    current_settings,
    current_vault_secrets,
)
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
from .providers import (
    _call_anthropic,
    _call_gemini,
    _call_ollama,
    _call_openai,
    _call_provider,
    _call_with_agent_system,
    _call_with_recommendation,
    _post_with_retry,
    _retry_delay_for_response,
    check_user_input,
)
from .text import (
    JSON_OBJECT_PATTERN,
    _clean_text,
    _cluster_id,
    _extract_anthropic_text,
    _extract_decision_payload,
    _extract_gemini_text,
    _extract_openai_text,
    _format_upstream_risks,
    _format_upstream_style,
    _language_context,
    _logicnode_languages,
    _logicnode_payload,
    _logicnode_sources,
    _logicnode_text,
    _normalize_agent_choice,
    _normalize_text_list,
    _pm_ambiguity_score,
    _pm_product_clarifying_questions,
    _priority,
    _safe_context_json,
    _safe_filename,
    _sanitize_context_value,
    _standard_node_id,
    _string_list,
    _strip_code_fences,
)

__all__ = [
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_TIMEOUT_SECONDS",
    "ANTHROPIC_VERSION",
    "AnthropicAdapter",
    "AssistantTurn",
    "CEO_AGENT_ID",
    "Citation",
    "GEMINI_API_KEY",
    "GEMINI_BASE_URL",
    "GEMINI_TIMEOUT_SECONDS",
    "GeminiAdapter",
    "LLM_SAFETY_BLOCK_ENABLED",
    "ModelCapabilities",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "OPENAI_TIMEOUT_SECONDS",
    "OllamaAdapter",
    "OpenAIAdapter",
    "PROMPT_GUARD_BLOCK_ENABLED",
    "PROMPT_GUARD_BLOCK_LEVEL",
    "ProviderAdapter",
    "ServerToolUse",
    "TokenUsage",
    "ToolCall",
    "ToolDefinition",
    "check_user_input",
    "confirm_capabilities_from_preflight",
    "current_agent_id",
    "current_mission_id",
    "current_settings",
    "current_vault_secrets",
    "get_circuit_state",
    "get_model_capabilities",
    "get_provider_adapter",
    "get_provider_health_summary",
    "is_circuit_open",
    "list_model_capabilities",
    "record_failure",
    "record_success",
    "reset_circuit_breakers",
    "reset_preflight_confirmations",
    "CIRCUIT_OPEN_SECONDS",
    "CIRCUIT_OPEN_THRESHOLD",
]

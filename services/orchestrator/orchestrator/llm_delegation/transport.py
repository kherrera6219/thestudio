"""How a model call travels: the request, its retries, and what a refusal means.

Shared by the provider modules (``openai_api``, ``anthropic_api``, ``gemini_api``,
``ollama_api``). ``providers`` picks between them.
"""

from __future__ import annotations

import contextlib
import contextvars
import importlib
import logging
import re
from collections.abc import Iterator
from typing import Any, cast

import httpx

from ..http_outcomes import NEVER_SENT
from .config import (
    _RETRYABLE_HTTP_ERRORS,
    current_agent_id,
    current_vault_secrets,
    note_unanswered_call,
)

LOGGER = logging.getLogger(__name__)


def _pkg() -> Any:
    """Return the public ``llm_delegation`` package module.

    Transport helpers resolve a handful of mutable symbols (API keys, retry
    constants, ``httpx``/``asyncio``, and the provider call functions) through
    this accessor so that tests which ``monkeypatch.setattr`` them on the
    package namespace continue to affect the live call sites after the
    monolith was split into this package (issue #186).
    """
    return importlib.import_module(__package__)


def _retry_delay_for_response(response: httpx.Response, default_delay: float) -> float:
    retry_after = response.headers.get("Retry-After")
    if retry_after is None:
        return default_delay
    try:
        parsed_delay = float(retry_after)
    except ValueError:
        return default_delay
    return max(default_delay, parsed_delay)


async def _send_rho_traffic_control(
    *,
    rate_limit_action: str,
    agent_target: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Report a rate limit on the protocol bus, where the console shows it. Never raises."""
    import asyncio

    from ..protocol_bus_emissions import EMISSION_KEY, PBLA_TRAFFIC_TELEMETRY
    from ..protocol_bus_producer import send_rho_control
    from ..settings import load_settings

    try:
        await asyncio.to_thread(
            send_rho_control,
            settings=load_settings(),
            sender="AGENT-03-BROKER",
            recipient="broadcast",
            token_budget=0,
            rate_limit_action=rate_limit_action,
            agent_target=agent_target,
            metadata={EMISSION_KEY: PBLA_TRAFFIC_TELEMETRY, **(metadata or {})},
        )
    except Exception:
        LOGGER.warning("could not report a rate limit on the protocol bus: %s", agent_target)


# Set when the last model call in this context got a reply that was cut off at the model's
# output limit. The provider is working, the reply was only too long, so it must not open
# the circuit breaker.
_LAST_REPLY_TRUNCATED: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "llm_last_reply_truncated", default=False
)

# Set when the last provider call in this context was refused because the
# provider account itself is out of money -- a 429 that no retry can fix.
_LAST_QUOTA_EXHAUSTED: contextvars.ContextVar[str] = contextvars.ContextVar(
    "llm_last_quota_exhausted", default=""
)
# Deliberately narrow: an ordinary per-minute rate limit is also a 429 (and
# Gemini also calls it RESOURCE_EXHAUSTED); only account-level refusals match.
_HARD_QUOTA_MARKERS = (
    "spending cap",
    "spend cap",
    "insufficient_quota",
    "credit balance is too low",
    "billing hard limit",
)


def _hard_quota_reason(response: Any) -> str:
    """The provider's message when a 429 means the account is out of quota, else ''."""
    try:
        text = str(response.text or "")
    except Exception:
        return ""
    lowered = text.lower()
    if not any(marker in lowered for marker in _HARD_QUOTA_MARKERS):
        return ""
    with contextlib.suppress(ValueError, AttributeError, TypeError):
        body = response.json()
        error = body.get("error") if isinstance(body, dict) else None
        message = error.get("message") if isinstance(error, dict) else None
        if message:
            return str(message).strip()[:300]
    return text.strip()[:300]


_INLINE_MEDIA = re.compile(
    r"data:((?:image|audio|application)/[a-zA-Z0-9.+-]+);base64,([a-zA-Z0-9+/]+=*)"
)


def split_inline_media(prompt: str) -> Iterator[tuple[str, str]]:
    """The prompt in order, as ``("", text)`` and ``(mime type, base64 data)`` pieces."""
    last = 0
    for match in _INLINE_MEDIA.finditer(prompt):
        if before := prompt[last : match.start()].strip():
            yield "", before
        yield match.group(1), match.group(2)
        last = match.end()
    if after := prompt[last:].strip():
        yield "", after


def provider_key(provider: str) -> str:
    """The key from the console's vault for this request, else the one in the environment."""
    vault = current_vault_secrets.get() or {}
    return str(vault.get(f"{provider}_api_key") or getattr(_pkg(), f"{provider.upper()}_API_KEY"))


async def _post_once(
    url: str,
    *,
    json_payload: dict[str, Any],
    headers: dict[str, str],
    timeout: float,
    params: dict[str, str] | None,
) -> httpx.Response:
    """One attempt. Sent without an answer (a timeout, a cancellation), it may be billed."""
    sending = False
    response: httpx.Response | None = None
    try:
        async with _pkg().httpx.AsyncClient(timeout=timeout) as client:
            sending = True
            response = await client.post(url, json=json_payload, headers=headers, params=params)
        return cast("httpx.Response", response)
    except BaseException as exc:
        turned_down = response is not None and response.status_code >= 400
        if sending and not turned_down and not isinstance(exc, NEVER_SENT):
            note_unanswered_call()
        raise


async def _post_with_retry(
    url: str,
    *,
    json_payload: dict[str, Any],
    headers: dict[str, str],
    timeout: float,
    call_context: str,
    params: dict[str, str] | None = None,
) -> httpx.Response | None:
    """POST *url* with exponential-backoff retry on transient failures.

    Returns the response on success (any status code), or ``None`` after all
    retry attempts are exhausted.  The caller is responsible for checking the
    status code and treating non-2xx as an error.
    """
    pkg = _pkg()
    max_retries = pkg._LLM_MAX_RETRIES
    delay = pkg._LLM_RETRY_BASE_SECONDS
    for attempt in range(1, max_retries + 1):
        try:
            response = await _post_once(
                url, json_payload=json_payload, headers=headers, timeout=timeout, params=params
            )
            if response.status_code == 429 and (quota_reason := _hard_quota_reason(response)):
                # The account is out of money: no retry can succeed.
                LOGGER.warning(
                    "%s refused: provider account quota exhausted (%s); not retrying",
                    call_context,
                    quota_reason,
                )
                _LAST_QUOTA_EXHAUSTED.set(quota_reason)
                return response
            # Retry on 429 and 5xx responses only.
            if response.status_code == 429 or response.status_code >= 500:
                if response.status_code == 429:
                    await _send_rho_traffic_control(
                        rate_limit_action="retry_backoff",
                        agent_target=current_agent_id.get() or "unknown",
                        metadata={
                            "call_context": call_context,
                            "status_code": response.status_code,
                            "attempt": attempt,
                        },
                    )
                if attempt < max_retries:
                    retry_delay = _retry_delay_for_response(response, delay)
                    LOGGER.warning(
                        "%s attempt %d/%d returned %s — retrying in %.1fs",
                        call_context,
                        attempt,
                        max_retries,
                        response.status_code,
                        retry_delay,
                    )
                    await pkg.asyncio.sleep(retry_delay)
                    delay *= 2
                    continue
            return response
        except _RETRYABLE_HTTP_ERRORS as exc:
            # str() of an httpx timeout is empty, which logged "network error ()"
            # and hid that every attempt was a timeout. Always name the type.
            error_label = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            if isinstance(exc, pkg.httpx.ReadTimeout):
                # The provider accepted the request but did not finish within
                # the timeout. Re-sending the identical request takes just as
                # long, so retrying only multiplies the wait (12 x 180 s on
                # 2026-11-23). Connect/pool timeouts are still retried.
                LOGGER.warning(
                    "%s timed out after %.0fs waiting for the response (%s); not retrying "
                    "an identical request",
                    call_context,
                    timeout,
                    error_label,
                )
                return None
            if attempt < max_retries:
                LOGGER.warning(
                    "%s attempt %d/%d network error (%s) — retrying in %.1fs",
                    call_context,
                    attempt,
                    max_retries,
                    error_label,
                    delay,
                )
                await pkg.asyncio.sleep(delay)
                delay *= 2
            else:
                LOGGER.warning(
                    "%s all %d attempts failed: %s", call_context, max_retries, error_label
                )
    return None


async def post_for_json(
    url: str,
    *,
    json_payload: dict[str, Any],
    headers: dict[str, str],
    timeout: float,
    call_context: str,
) -> dict[str, Any] | None:
    """POST and return the reply's JSON object; None, with the reason logged, otherwise."""
    response = await _pkg()._post_with_retry(
        url,
        json_payload=json_payload,
        headers=headers,
        timeout=timeout,
        call_context=call_context,
    )
    if response is None:
        return None
    if response.status_code >= 400:
        # The start of the body names a wrong model or setting.
        with contextlib.suppress(Exception):
            LOGGER.warning(
                "%s status=%s body=%s", call_context, response.status_code, response.text[:300]
            )
        return None
    try:
        body = response.json()
    except ValueError:
        LOGGER.warning("%s reply was not JSON", call_context)
        note_unanswered_call()  # it was answered, so billed, but does not say how much
        return None
    return body if isinstance(body, dict) else None


def section(body: dict[str, Any], key: str) -> dict[str, Any]:
    usage = body.get(key)
    return usage if isinstance(usage, dict) else {}

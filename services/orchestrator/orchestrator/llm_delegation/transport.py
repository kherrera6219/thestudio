"""How a model call travels: the request, its retries, and what a refusal means.

Shared by the provider modules (``openai_api``, ``anthropic_api``, ``gemini_api``,
``ollama_api``). ``providers`` picks between them.
"""

from __future__ import annotations

import contextlib
import contextvars
import importlib
import logging
import random
import re
import time
from collections.abc import Iterator
from typing import Any, cast

import httpx

from shared_runtime import http_pool

from .. import job_stop
from ..http_outcomes import NEVER_SENT, asked_wait_seconds
from .config import (
    _RETRYABLE_HTTP_ERRORS,
    current_agent_id,
    current_vault_secrets,
    note_unanswered_call,
)

LOGGER = logging.getLogger(__name__)
_monotonic = time.monotonic  # the tests put their own clock here


def _pkg() -> Any:
    """Return the public ``llm_delegation`` package module.

    Transport helpers resolve a handful of mutable symbols (API keys, retry
    constants, ``httpx``/``asyncio``, and the provider call functions) through
    this accessor so that tests which ``monkeypatch.setattr`` them on the
    package namespace continue to affect the live call sites after the
    monolith was split into this package (issue #186).
    """
    return importlib.import_module(__package__)


class _Retries:
    """When to try a failed call again, and when to stop.

    The pauses are random up to a limit that doubles each time (full jitter), so that calls
    which failed together do not come back together. A provider that names a time is never
    asked before it. Nothing starts after the budget has run out.
    """

    def __init__(self, call_context: str) -> None:
        self._call = call_context
        self._attempts: int = _pkg()._LLM_MAX_RETRIES
        self._budget: float = _pkg()._LLM_RETRY_BUDGET_SECONDS
        self._limit: float = _pkg()._LLM_RETRY_BASE_SECONDS
        self._started = _monotonic()
        self.attempt = 1

    async def again(self, problem: str, asked: float | None = None) -> bool:
        """Wait for the next attempt. False: this was the last one, and the log says why."""
        failed = f"{self._call} attempt {self.attempt}/{self._attempts} failed ({problem})"
        if self.attempt >= self._attempts:
            LOGGER.warning("%s; giving up", failed)
            return False
        pause = (asked or 0.0) + random.uniform(0.0, self._limit)  # nosec B311 - spreads load
        left = self._budget - (_monotonic() - self._started)
        if asked is not None and asked > left:
            LOGGER.error(
                "%s: the provider asks to wait %.0f s, longer than the %.0f s left for retries; "
                "not trying again",
                failed,
                asked,
                max(0.0, left),
            )
            return False
        if left <= 0:
            LOGGER.warning("%s; the %.0f s for retries are used up", failed, self._budget)
            return False
        pause = min(pause, left)
        LOGGER.warning("%s; trying again in %.1f s", failed, pause)
        await job_stop.pause(pause)
        self._limit *= 2
        self.attempt += 1
        return True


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
    r"data:((?:image|audio|video|application)/[a-zA-Z0-9.+-]+(?:;[a-z]+=[0-9.]+)*)"
    r";base64,([a-zA-Z0-9+/]+=*)"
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
        connections = http_pool.shared("writing-models")
        async with _pkg().httpx.AsyncClient(timeout=timeout, transport=connections) as client:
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
    """POST *url*, trying again after failures that may pass (see ``_Retries``).

    Nothing is sent once the job was asked to stop: that raises ``job_stop.StopRequested``.
    Returns the last response, whatever its status, or ``None`` when no answer came. The
    caller checks the status code and treats non-2xx as an error.
    """
    pkg = _pkg()
    retries = _Retries(call_context)
    while True:
        job_stop.check()  # also before another provider is asked instead
        try:
            response = await _post_once(
                url, json_payload=json_payload, headers=headers, timeout=timeout, params=params
            )
        except http_pool.ConnectionWasClosed as exc:
            # The provider may have read the request, and then it bills it. A connection that
            # was kept from an earlier call is no reason to pay twice.
            LOGGER.warning("%s was cut off (%s); not sent again", call_context, exc)
            return None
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
            if await retries.again(f"network error: {error_label}"):
                continue
            return None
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
        if response.status_code != 429 and response.status_code < 500:
            return response
        if response.status_code == 429:
            await _send_rho_traffic_control(
                rate_limit_action="retry_backoff",
                agent_target=current_agent_id.get() or "unknown",
                metadata={
                    "call_context": call_context,
                    "status_code": response.status_code,
                    "attempt": retries.attempt,
                },
            )
        asked = asked_wait_seconds(response)
        if not await retries.again(f"status {response.status_code}", asked):
            return response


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

"""Protocol Bus producer helpers — POST typed messages to the protocol-bus-mcp
``/send`` endpoint.

The bus authenticates each request with the shared ``X-API-Key`` (validated via
``hmac.compare_digest`` against ``MCP_API_KEY``) and requires the ``X-Agent-Id``
header to equal the envelope ``sender``. Senders must match the bus
``AGENT_ID_PATTERN`` (``^AGENT-\\d{2}-[A-Z0-9-]+$``).

Sends remain non-raising by default. EDCP command paths can decide whether a
``False`` return should block their own progression once a lane becomes
load-bearing.
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any, cast

import httpx

from shared_runtime import http_pool

from . import own_calls

LOGGER = logging.getLogger(__name__)


def _protocol_bus_url(settings: Any) -> str | None:
    url = str(
        getattr(settings, "protocol_bus_url", "") or getattr(settings, "mcp_url", "") or ""
    ).strip()
    return url or None


def _protocol_bus_api_key(settings: Any) -> str:
    return str(
        getattr(settings, "protocol_bus_api_key", "") or getattr(settings, "mcp_api_key", "") or ""
    )


def _ask(
    method: str, url: str, *, headers: dict[str, Any], timeout: float, body: bytes | None = None
) -> httpx.Response:
    with httpx.Client(timeout=timeout, transport=http_pool.shared_sync("protocol-bus")) as client:
        return client.request(method, url, headers=headers, content=body)


def send_protocol_message(
    *,
    settings: Any,
    protocol: str,
    sender: str,
    recipient: str | list[str],
    payload: dict[str, Any],
    priority: str = "normal",
    correlation_id: str | None = None,
    timeout: float = 5.0,
) -> bool:
    """POST a single message to the Protocol Bus ``/send`` endpoint.

    Returns True when the bus accepts the message (HTTP < 300). Returns False —
    never raises — on a missing URL, network error, or non-2xx response, so
    callers can treat this as fire-and-forget telemetry.
    """
    bus_url = _protocol_bus_url(settings)
    if not bus_url:
        LOGGER.debug(
            "protocol_bus_producer: Protocol Bus URL not configured, skipping %s send",
            protocol,
        )
        return False

    request_body = {
        "schema_version": "v1",
        "protocol": protocol,
        "sender": sender,
        "recipient": recipient,
        "correlation_id": correlation_id or f"{protocol}-{uuid.uuid4()}",
        "priority": priority,
        "payload": payload,
    }

    try:
        body = json.dumps(request_body, separators=(",", ":")).encode("utf-8")
        given = {
            "Content-Type": "application/json",
            "X-API-Key": _protocol_bus_api_key(settings),
            "X-Agent-Id": sender,
        }
        with own_calls.calling("protocol-bus-mcp", "/send", given) as headers:
            address = f"{bus_url.rstrip('/')}/send"
            status = _ask("POST", address, headers=headers, timeout=timeout, body=body).status_code
        if status < 300:
            LOGGER.info(
                "protocol_bus_producer: %s message sent sender=%s recipient=%s",
                protocol,
                sender,
                recipient,
            )
            return True
        LOGGER.warning(
            "protocol_bus_producer: %s send returned HTTP %s (sender=%s)",
            protocol,
            status,
            sender,
        )
        return False
    except Exception as exc:
        LOGGER.warning(
            "protocol_bus_producer: %s send failed (sender=%s): %s",
            protocol,
            sender,
            exc,
        )
        return False


def fetch_lane_activity(*, settings: Any, timeout: float = 3.0) -> dict[str, Any] | None:
    """GET the Protocol Bus MCP's read-only ``/lane-stats`` snapshot.

    PBLA-05 observability only — never raises, returns ``None`` on any
    missing URL, network error, or non-2xx response so callers (the
    operations-summary route) can treat a bus outage as "unknown" rather
    than fail the whole snapshot.
    """
    bus_url = _protocol_bus_url(settings)
    if not bus_url:
        return None
    try:
        given = {
            "X-API-Key": _protocol_bus_api_key(settings),
            "X-Agent-Id": "AGENT-00-ORCHESTRATOR",
        }
        with own_calls.calling("protocol-bus-mcp", "/lane-stats", given) as headers:
            address = f"{bus_url.rstrip('/')}/lane-stats"
            answer = _ask("GET", address, headers=headers, timeout=timeout)
        if answer.status_code >= 300:
            LOGGER.warning(
                "protocol_bus_producer: lane-stats fetch returned HTTP %s", answer.status_code
            )
            return None
        return cast("dict[str, Any] | None", answer.json())
    except (httpx.HTTPError, TimeoutError, ValueError) as exc:
        LOGGER.warning("protocol_bus_producer: lane-stats fetch failed: %s", exc)
        return None
    except Exception as exc:
        LOGGER.warning("protocol_bus_producer: lane-stats fetch failed unexpectedly: %s", exc)
        return None


def send_rho_control(
    *,
    settings: Any,
    sender: str,
    recipient: str | list[str],
    token_budget: int,
    rate_limit_action: str,
    agent_target: str,
    metadata: dict[str, Any] | None = None,
    priority: str = "normal",
    correlation_id: str | None = None,
) -> bool:
    """Send a Protocol Rho traffic-control/routing telemetry message."""
    rho_payload = {
        "schema_version": "v1",
        "token_budget": int(token_budget),
        "rate_limit_action": rate_limit_action,
        "agent_target": agent_target,
        "metadata": metadata or {},
    }
    return send_protocol_message(
        settings=settings,
        protocol="rho",
        sender=sender,
        recipient=recipient,
        payload=rho_payload,
        priority=priority,
        correlation_id=correlation_id,
    )

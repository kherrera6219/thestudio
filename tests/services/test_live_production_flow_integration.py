import json
import os
import time
import uuid
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import pytest
from live_stack_auth import (
    http_timeout_seconds,
    probe_timeout_seconds,
    resolve_internal_service_api_key,
    skip_or_fail,
)

# 127.0.0.1, not localhost: compose binds these ports on IPv4 only
# (ORCHESTRATOR_HOST_BIND defaults to 127.0.0.1), while `localhost` resolves
# ::1 first on Windows and pays a fallback penalty -- measured at 2.09s vs
# 0.02s. That inflated the first request past the old 4s timeout, whose
# OSError the probe read as "stack unreachable", producing a green run that
# verified nothing.
GATEWAY_BASE_URL = os.getenv("LIVE_GATEWAY_URL", "http://127.0.0.1:8200").rstrip("/")
ORCHESTRATOR_BASE_URL = os.getenv("LIVE_ORCHESTRATOR_URL", "http://127.0.0.1:8201").rstrip("/")
# Shared with the extended suite so the two cannot drift again; the 4.0s that
# used to live here made this suite skip against a healthy stack.
HTTP_TIMEOUT_SECONDS = http_timeout_seconds()
PROBE_TIMEOUT_SECONDS = probe_timeout_seconds()
LIVE_STACK_ENABLED = (
    os.getenv("LIVE_STACK_ENABLED", "").strip().lower()
    in {"1", "true", "yes", "on"}
)
INTERNAL_SERVICE_API_KEY = resolve_internal_service_api_key()


def _request_json(
    method: str,
    url: str,
    *,
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float | None = None,
) -> tuple[int, Any]:
    request_headers = {"Accept": "application/json"}
    # Authenticate every request from one place. The gateway runs
    # AUTH_MODE=api_key and every /v1/* route calls _require_reader_access,
    # which 401s without an x-api-key carrying the `read` role. Injecting it
    # per-call keeps a write from going out bare.
    # /readyz and /health ignore the header harmlessly.
    if INTERNAL_SERVICE_API_KEY:
        request_headers["x-api-key"] = INTERNAL_SERVICE_API_KEY
    if headers:
        request_headers.update(headers)
    body: bytes | None = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json")

    request = Request(url, data=body, method=method, headers=request_headers)
    with urlopen(request, timeout=timeout or HTTP_TIMEOUT_SECONDS) as response:
        status = int(response.status)
        raw = response.read().decode("utf-8")
    if not raw:
        return status, None
    return status, json.loads(raw)


def _require_live_stack() -> None:
    if not LIVE_STACK_ENABLED:
        pytest.skip("Live stack tests are opt-in; set LIVE_STACK_ENABLED=1 to run them.")
    if not INTERNAL_SERVICE_API_KEY:
        skip_or_fail(
            "No gateway credential resolved. Set LIVE_INTERNAL_SERVICE_API_KEY (or "
            "INTERNAL_SERVICE_API_KEY, or LIVE_ENV_FILE) to the value the running stack "
            "was started with."
        )
    try:
        gateway_status, gateway_ready = _request_json(
            "GET", f"{GATEWAY_BASE_URL}/readyz", timeout=PROBE_TIMEOUT_SECONDS
        )
        orchestrator_status, orchestrator_ready = _request_json(
            "GET", f"{ORCHESTRATOR_BASE_URL}/readyz", timeout=PROBE_TIMEOUT_SECONDS
        )
    except (URLError, TimeoutError, OSError) as exc:
        skip_or_fail(f"Live stack not reachable ({type(exc).__name__}).")

    if (
        gateway_status != 200
        or not isinstance(gateway_ready, dict)
        or not gateway_ready.get("ready")
    ):
        skip_or_fail("Gateway is not ready.")
    if (
        orchestrator_status != 200
        or not isinstance(orchestrator_ready, dict)
        or not orchestrator_ready.get("ready")
    ):
        skip_or_fail("Orchestrator is not ready.")


def test_live_runtime_reports_redis_and_db_ready() -> None:
    _require_live_stack()

    gateway_status, gateway_health = _request_json("GET", f"{GATEWAY_BASE_URL}/health")
    orchestrator_status, orchestrator_health = _request_json(
        "GET",
        f"{ORCHESTRATOR_BASE_URL}/health",
    )

    assert gateway_status == 200
    assert orchestrator_status == 200
    assert gateway_health["redis_healthy"] is True
    assert gateway_health["orchestrator_healthy"] is True
    assert orchestrator_health["redis_healthy"] is True
    assert orchestrator_health["db_ready"] is True


def test_live_production_create_and_read() -> None:
    """A production created through the gateway is stored and read back."""
    _require_live_stack()

    title = f"Live gate {uuid.uuid4().hex[:8]}"
    status, created = _request_json(
        "POST",
        f"{GATEWAY_BASE_URL}/v1/productions",
        payload={"title": title, "tier": "short", "brief": {}},
    )
    assert status == 201
    assert isinstance(created, dict)
    production_id = created.get("production_id") or created.get("id")
    assert production_id, created
    assert created.get("title") == title

    status, fetched = _request_json(
        "GET", f"{GATEWAY_BASE_URL}/v1/productions/{production_id}"
    )
    assert status == 200
    assert fetched.get("title") == title
    assert isinstance(fetched.get("scenes"), list)

    status, listing = _request_json("GET", f"{GATEWAY_BASE_URL}/v1/productions?limit=50")
    assert status == 200
    items = listing.get("productions", listing) if isinstance(listing, dict) else listing
    assert any(
        (item.get("production_id") or item.get("id")) == production_id for item in items
    )


def test_live_studio_spend_and_providers_are_served() -> None:
    _require_live_stack()

    status, spend = _request_json("GET", f"{GATEWAY_BASE_URL}/v1/studio/spend")
    assert status == 200 and isinstance(spend, dict)
    status, providers = _request_json("GET", f"{GATEWAY_BASE_URL}/v1/studio/providers")
    assert status == 200 and isinstance(providers, dict)
    # Provider keys are never echoed back.
    assert "sk-" not in json.dumps(providers)


def test_live_gateway_rejects_unknown_production() -> None:
    _require_live_stack()

    try:
        status, _ = _request_json(
            "GET", f"{GATEWAY_BASE_URL}/v1/productions/missing-{int(time.time())}"
        )
    except HTTPError as exc:
        status = exc.code
    assert status == 404

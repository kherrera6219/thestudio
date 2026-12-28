"""The one format of every error answer (``shared_runtime/api_errors.py``), as a check."""

from __future__ import annotations

from typing import Any

from shared_runtime import api_errors


def problems(answer: Any) -> list[str]:
    """What is wrong with an error answer of the gateway or the orchestrator."""
    status = answer.status_code
    if not answer.headers.get("content-type", "").startswith("application/json"):
        return [f"{status} is not JSON: {answer.text[:80]!r}"]
    body = answer.json()
    error = body.get("error") if isinstance(body, dict) else None
    if not isinstance(error, dict) or "detail" not in body:
        return [f"{status} has no error next to its detail: {answer.text[:200]}"]
    found = []
    if set(error) != {"code", "message", "next_step", "request_id"}:
        found.append(f"the error has the fields {sorted(error)}")
    for name, value in error.items():
        if not isinstance(value, str) or not value.strip():
            found.append(f"{name} is empty")
    known = api_errors.CODES.get(error.get("code", ""))
    if known is None:
        found.append(f"the code {error.get('code')} is not in the list")
    elif known.status != status:
        found.append(f"{error['code']} belongs to {known.status}, not to {status}")
    if error.get("request_id") != answer.headers.get("x-correlation-id"):
        found.append("the request id is not the one in the X-Correlation-Id header")
    return found

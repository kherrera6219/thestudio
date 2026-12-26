"""Whose request this is: noted by the key check, read by the log and by the calls it causes."""

from __future__ import annotations

from collections.abc import Mapping
from contextvars import ContextVar
from typing import Any

from fastapi import Response

from shared_runtime.audit_identity import ACTOR_HEADER, KEY_ID_HEADER, REQUEST_ID_HEADER, Actor

# One dict per request. The middleware makes it and the route, which runs in a copy of the
# context, fills the same one.
_request: ContextVar[dict[str, Any] | None] = ContextVar("gateway_caller", default=None)
_STRONGEST_FIRST = ("admin", "mutate", "worker", "internal", "read")


# Passed on as the caller sent them: an action that may be repeated safely, and a slow step
# that does not want to be waited for.
PASSED_ON = ("idempotency-key", "prefer")


def begin(request_id: str, sent: Mapping[str, str] | None = None) -> dict[str, Any]:
    request: dict[str, Any] = {"request_id": request_id, "actor": None, "role": ""}
    request["passed_on"] = {n: v for n in PASSED_ON if sent and (v := sent.get(n))}
    _request.set(request)
    return request


def note(actor: Actor, roles: set[str]) -> None:
    request = _request.get()
    if request is None:
        request = begin("")
    request["actor"] = actor
    known = [role for role in _STRONGEST_FIRST if role in roles]
    request["role"] = (known or sorted(roles) or [""])[0]


def headers() -> dict[str, str]:
    """What the orchestrator is told about the caller, next to the gateway's own key."""
    request = _request.get()
    if request is None:
        return {}
    actor: Actor | None = request["actor"]
    found = {ACTOR_HEADER: actor.name, KEY_ID_HEADER: actor.key_id} if actor else {}
    return found | ({REQUEST_ID_HEADER: request["request_id"]} if request["request_id"] else {})


def action_headers() -> dict[str, str]:
    """For a call that changes something: also what the caller asked about the action."""
    request = _request.get()
    return headers() | (request["passed_on"] if request else {})


async def answer_like(response: Response) -> None:
    """A dependency of routes that pass an answer on: its status and headers go here."""
    request = _request.get() or begin("")
    request["response"] = response


def pass_on(status_code: int, given: Mapping[str, str]) -> None:
    request = _request.get()
    response: Response | None = request.get("response") if request else None
    if response is None:
        return
    response.status_code = status_code
    response.headers.update(given)

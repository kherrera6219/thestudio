"""Whose request this is: noted by the key check, read by the log and by the calls it causes."""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any

from shared_runtime.audit_identity import ACTOR_HEADER, KEY_ID_HEADER, REQUEST_ID_HEADER, Actor

# One dict per request. The middleware makes it and the route, which runs in a copy of the
# context, fills the same one.
_request: ContextVar[dict[str, Any] | None] = ContextVar("gateway_caller", default=None)
_STRONGEST_FIRST = ("admin", "mutate", "worker", "internal", "read")


def begin(request_id: str) -> dict[str, Any]:
    request: dict[str, Any] = {"request_id": request_id, "actor": None, "role": ""}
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

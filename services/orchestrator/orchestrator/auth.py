from __future__ import annotations

import hmac
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass

from fastapi import Header, HTTPException

from shared_runtime import audit_identity as identity
from shared_runtime.api_error_answers import ApiProblem

from . import storage_audit
from .settings import Settings


@dataclass(frozen=True)
class AuthContext:
    api_key: str
    roles: set[str]


def _match_api_key(candidate: str, api_key_roles: dict[str, set[str]]) -> set[str] | None:
    # Walk every configured key and use a constant-time compare on each. Dict
    # .get(key) leaks timing via hash lookup + Python's short-circuiting `==`
    # on str; hmac.compare_digest is the safe primitive.
    candidate_bytes = candidate.encode("utf-8")
    matched: set[str] | None = None
    for stored_key, roles in api_key_roles.items():
        if hmac.compare_digest(candidate_bytes, stored_key.encode("utf-8")):
            matched = roles
    return matched


def _text(value: object) -> str | None:
    """A header; anything else means the check was called directly, without a request."""
    return value if isinstance(value, str) else None


def _same(left: str, right: str) -> bool:
    return bool(right) and hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def _actor(settings: Settings, api_key: str, named: identity.Actor | None) -> identity.Actor:
    """Whose request this is, for the activity log: the key, never a name from the body.

    ``named`` is the caller the gateway checked. Only the internal service key may name one.
    """
    if _same(api_key, settings.internal_service_api_key):
        return named or identity.Actor(identity.CONSOLE, identity.key_id(api_key))
    name = identity.EXTRA
    if _same(api_key, settings.admin_api_key):
        name = identity.ADMIN
    elif _same(api_key, settings.readonly_api_key):
        name = identity.READ_ONLY
    elif any(_same(api_key, key) for key in settings.agent_service_api_keys.values()):
        name = identity.ROLE_KEY
    return identity.Actor(name, identity.key_id(api_key))


@dataclass(frozen=True)
class Caller:
    actor: identity.Actor
    roles: set[str]


def who_asks(settings: Settings, headers: Mapping[str, str]) -> Caller | None:
    """The caller of a request that is not at its route yet; None without a known key."""
    api_key = headers.get("x-api-key", "")
    roles = _match_api_key(api_key, settings.api_key_roles) if api_key else None
    if roles is None:
        return None
    named = identity.actor_from_headers(
        headers.get(identity.ACTOR_HEADER), headers.get(identity.KEY_ID_HEADER)
    )
    return Caller(_actor(settings, api_key, named), roles)


def require_roles(
    settings: Settings, allowed_roles: set[str]
) -> Callable[..., Awaitable[AuthContext]]:
    api_key_roles = settings.api_key_roles

    async def _dependency(
        x_api_key: str | None = Header(default=None),
        actor_name: str | None = Header(
            default=None, alias=identity.ACTOR_HEADER, include_in_schema=False
        ),
        key_id: str | None = Header(
            default=None, alias=identity.KEY_ID_HEADER, include_in_schema=False
        ),
        request_id: str | None = Header(
            default=None, alias=identity.REQUEST_ID_HEADER, include_in_schema=False
        ),
    ) -> AuthContext:
        if not x_api_key:
            raise ApiProblem(401, "x-api-key header is required", code="key_missing")

        roles = _match_api_key(x_api_key, api_key_roles)
        if roles is None:
            raise HTTPException(status_code=401, detail="invalid api key")

        if allowed_roles and roles.isdisjoint(allowed_roles):
            raise HTTPException(status_code=403, detail="insufficient role for endpoint")

        named = identity.actor_from_headers(_text(actor_name), _text(key_id))
        storage_audit.current_actor.set(_actor(settings, x_api_key, named))
        storage_audit.current_request_id.set(identity.clean_request_id(_text(request_id)))
        return AuthContext(api_key=x_api_key, roles=roles)

    return _dependency

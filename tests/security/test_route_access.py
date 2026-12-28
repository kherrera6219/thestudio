"""Every route of the gateway and the orchestrator, asked with every kind of key.

The routes come from the apps themselves. ``GATEWAY`` and ``ORCHESTRATOR`` below say which
level each one has, ``*_GRANTS`` which key passes which level; both are reviewed by hand. A new
route fails until it has a line here. Think about who should reach it before you add one.
"""

from __future__ import annotations

import dataclasses
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from fastapi import FastAPI, routing
from fastapi.testclient import TestClient
from starlette.responses import JSONResponse
from starlette.routing import Route

ROOT = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT / "services" / "api-gateway"))
sys.path.append(str(ROOT / "services" / "orchestrator"))
sys.path.append(str(ROOT / "tests" / "services"))

import error_format
from api_gateway import main as gateway
from api_gateway import proxy as gateway_proxy
from api_gateway import settings as gateway_settings
from orchestrator import auth as orchestrator_auth
from orchestrator import main as orchestrator

IN = "in"
P = "/v1/productions/{production_id}"
Q = "/internal/productions/{production_id}"

DOCS = """
    GET /openapi.json   HEAD /openapi.json   GET /docs   HEAD /docs
    GET /docs/oauth2-redirect   HEAD /docs/oauth2-redirect   GET /redoc   HEAD /redoc
"""

GATEWAY: dict[str, str] = {
    "public": f"{DOCS} GET /   GET /health   GET /readyz   GET /metrics",
    "read": f"""
        GET /v1/operations/summary   GET /v1/operations/agents   GET /v1/operations/events
        GET /v1/operations/agent-events   GET /v1/operations/agent-integrations   GET /v1/operations/settings
        GET /v1/operations/alerts   GET /v1/operations/health   GET /v1/stream/state
        GET /v1/productions   GET {P}   GET {P}/masters   GET {P}/masters/{{asset_id}}/provenance
        GET {P}/assets   GET {P}/assets/{{asset_id}}/content   GET {P}/changes   GET {P}/produce
        GET {P}/acts   GET {P}/bible   GET {P}/status-sheet   GET {P}/creative-record
        GET {P}/export   GET {P}/export/editors   GET {P}/timeline
        GET /v1/studio/spend   GET /v1/studio/providers   GET /v1/studio/benchmark
        GET /v1/studio/references   GET /v1/studio/looks
        GET /v1/audit   GET /v1/audit/verify   GET /v1/audit/export
    """,
    "mutate": f"""
        POST /v1/operations/alerts/{{alert_id}}/state
        POST /v1/productions   POST {P}/producer   POST {P}/rights-review   POST {P}/lock-brief
        POST {P}/script   POST {P}/approve-estimate   POST {P}/changes   POST {P}/apply-changes
        POST {P}/draft   POST {P}/fix-plan   POST {P}/film-note
        POST {P}/shots/{{shot_id}}/choice
        POST {P}/produce   POST {P}/stop   POST {P}/review   POST {P}/acts/{{act}}/review
        POST {P}/cleanup   POST /v1/studio/benchmark
        POST {P}/edit-shot   POST {P}/own-picture   POST {P}/repair-shot   POST {P}/language
        POST {P}/publishing
        POST {P}/cast   POST {P}/series   POST {P}/look   POST {P}/storyboard/generate   POST {P}/timeline
        POST /v1/studio/benchmark/stop
        DELETE {P}   POST {P}/restore   POST {P}/delete-for-good
        POST /v1/audit/key-changes
    """,
    "admin": """
        POST /v1/maintenance/diagnostics   GET /v1/maintenance/backups
        POST /v1/maintenance/backup   POST /v1/maintenance/restore
        POST /v1/maintenance/prune-audit
        POST /v1/maintenance/restore-test   GET /v1/maintenance/upkeep
        GET /v1/maintenance/media-cleanup   POST /v1/maintenance/media-cleanup
    """,
}

ORCHESTRATOR: dict[str, str] = {
    "public": f"{DOCS} GET /health   GET /livez   GET /readyz   GET /metrics",
    "internal": f"""
        GET /internal/broker/provider-health   POST /internal/agents/heartbeat
        GET /internal/prompt-registry   GET /internal/operations/summary
        GET /internal/operations/agents   GET /internal/operations/agent-integrations   GET /internal/operations/settings
        GET /internal/operations/events   GET /internal/operations/agent-events
        GET /internal/operations/alerts   GET /internal/operations/health
        GET /internal/productions   GET {Q}   GET {Q}/assets   GET {Q}/shots/{{shot_id}}/takes
        GET {Q}/estimate   GET {Q}/shoot   GET {Q}/produce   GET {Q}/render   GET {Q}/masters
        GET {Q}/assets/{{asset_id}}/content   GET {Q}/masters/{{asset_id}}/provenance
        GET {Q}/changes   GET {Q}/acts   GET {Q}/bible   GET {Q}/status-sheet
        GET {Q}/creative-record   GET {Q}/export   GET {Q}/export/editors
        GET {Q}/timeline
        GET /internal/studio/providers   GET /internal/studio/spend
        GET /internal/studio/benchmark   GET /internal/studio/references
        GET /internal/studio/looks
        GET /internal/audit   GET /internal/audit/verify   GET /internal/audit/export
    """,
    "mutate": f"""
        POST /internal/operations/alerts/{{alert_id}}/state
        POST /internal/productions   PATCH {Q}   PUT {Q}/shot-plan   POST {Q}/assets
        POST {Q}/shots/{{shot_id}}/takes   PATCH {Q}/takes/{{take_id}}
        POST {Q}/producer   POST {Q}/rights-review   POST {Q}/lock-brief   POST {Q}/script
        POST {Q}/approve-estimate   POST {Q}/generate   POST {Q}/storyboard/generate
        POST {Q}/shoot   POST {Q}/qc   POST {Q}/produce   POST {Q}/stop   POST {Q}/render
        POST {Q}/draft   POST {Q}/fix-plan   POST {Q}/film-note
        POST {Q}/shots/{{shot_id}}/choice
        POST {Q}/review   POST {Q}/changes   POST {Q}/apply-changes
        POST {Q}/own-picture   POST {Q}/repair-shot   POST {Q}/language
        POST {Q}/publishing
        POST {Q}/cast   POST {Q}/series   POST {Q}/look
        POST {Q}/edit-shot   POST {Q}/timeline
        POST {Q}/acts/{{act}}/review   POST {Q}/cleanup   POST /internal/studio/benchmark
        POST /internal/studio/benchmark/stop
        POST {Q}/trash   POST {Q}/restore   POST {Q}/delete-for-good
        POST /internal/audit/key-changes
    """,
    "maintenance": """
        POST /internal/maintenance/diagnostics   GET /internal/maintenance/backups
        POST /internal/maintenance/backup   POST /internal/maintenance/restore
        POST /internal/maintenance/prune-audit
        POST /internal/maintenance/restore-test   GET /internal/maintenance/upkeep
        GET /internal/maintenance/media-cleanup   POST /internal/maintenance/media-cleanup
    """,
    "admin": "POST /v1/maintenance/prune-audit",
}

GATEWAY_GRANTS = """
    caller         public  read  mutate  admin
    none           in      401   401     401
    wrong          in      401   401     401
    guest          in      403   403     403
    read           in      in    403     403
    operator       in      in    in      403
    service        in      in    in      403
    admin          in      in    in      in
    agent          in      401   401     401
    bad-token      in      401   401     401
    expired-token  in      401   401     401
    token          in      403   403     403
    observe        in      in    403     403
    mutate         in      403   in      403
    token-admin    in      403   403     in
"""
# "maintenance": the gateway has asked for an administrator before it uses its own key there.
ORCHESTRATOR_GRANTS = """
    caller    public  internal  mutate  maintenance  admin
    none      in      401       401     401          401
    wrong     in      401       401     401          401
    guest     in      403       403     403          403
    read      in      403       403     403          403
    operator  in      403       in      403          403
    service   in      in        in      in           403
    admin     in      in        in      in           in
    agent     in      in        in      403          403
"""
# "guest" is a key whose role opens nothing, "agent" one of the per-role keys, "service" the
# key the gateway uses; "token" is a valid bearer token without a role.
KEYS = {
    name: f"{name}-key"
    for name in ("wrong", "guest", "read", "operator", "service", "admin", "agent")
}
EXTRA_KEYS = f"{KEYS['operator']}=mutate,read;{KEYS['guest']}=guest"
SIGNING = "only-for-this-test-" * 3
VALUES = {
    "production_id": "p1",
    "asset_id": "a1",
    "alert_id": "a1",
    "shot_id": "s1",
    "take_id": "t1",
    "act": "1",
}


def _levels(table: dict[str, str]) -> dict[str, str]:
    """The table as ``{"GET /path": level}``."""
    found: dict[str, str] = {}
    for level, text in table.items():
        words = text.split()
        for method, path in zip(words[::2], words[1::2], strict=True):
            assert f"{method} {path}" not in found, f"{method} {path} is listed twice"
            found[f"{method} {path}"] = level
    return found


def _grants(table: str) -> dict[str, dict[str, str]]:
    """The table as ``{caller: {level: "in", "401" or "403"}}``."""
    head, *rows = [line.split() for line in table.strip().splitlines()]
    return {row[0]: dict(zip(head[1:], row[1:], strict=True)) for row in rows}


def _routes(routes: list[Any], prefix: str = "") -> Iterator[str]:
    for route in routes:
        included = getattr(route, "original_router", None)
        if included is not None:
            yield from _routes(included.routes, prefix + route.include_context.prefix)
            continue
        # A mounted app or a WebSocket would answer without being in the table.
        assert isinstance(route, (Route, routing.APIRoute)), f"unknown kind of route: {route!r}"
        for method in sorted(route.methods or ()):
            yield f"{method} {prefix}{route.path}"


def _token(secret: str = SIGNING, *, age: int = 0, **claims: Any) -> dict[str, str]:
    now = int(time.time()) - age
    token = jwt.encode({"sub": "someone", "iat": now, "exp": now + 600, **claims}, secret, "HS256")
    return {"Authorization": f"Bearer {token}"}


def _headers() -> dict[str, dict[str, str]]:
    return {"none": {}, **{name: {"X-API-Key": key} for name, key in KEYS.items()}}


def _tokens() -> dict[str, dict[str, str]]:
    return {
        "bad-token": _token("another-secret-" * 4, roles=["admin", "mutate", "observe"]),
        "expired-token": _token(age=7200, roles=["admin", "mutate", "observe"]),
        "token": _token(),
        "observe": _token(roles=["observe"]),
        "mutate": _token(roles=["mutate"]),
        "token-admin": _token(roles=["admin"]),
    }


BODIES: dict[str, Any] = {
    "/v1/productions": {"title": "x"},
    f"{P}/producer": {"message": "hi"},
    f"{P}/lock-brief": {"cost_cap_usd": 5},
    f"{P}/approve-estimate": {"cost_cap_usd": 5},
    f"{P}/edit-shot": {"shot_id": "s1"},
    f"{P}/own-picture": {"kind": "style", "picture_base64": "AAAA"},
    f"{P}/cast": {"asset_id": "a1"},
    f"{P}/shots/{{shot_id}}/choice": {"choice": "refilm"},
    f"{P}/language": {"language": "es"},
    f"{P}/repair-shot": {"shot_id": "s1", "instruction": "make it blue"},
    f"{P}/apply-changes": {"plan_id": "c1"},
    f"{P}/review": {"decision": "approve"},
    f"{P}/acts/{{act}}/review": {"decision": "approve"},
    "/v1/operations/alerts/{alert_id}/state": {"state": "resolved"},
    "/v1/audit/key-changes": {"slot_id": "x", "change": "add", "stage": "started"},
    "/v1/maintenance/restore": {"name": "studio-backup-20200101-000000"},
    "/v1/maintenance/media-cleanup": {"enabled": False, "days": 30},
}


def _check(
    app: FastAPI,
    table: dict[str, str],
    grants: dict[str, dict[str, str]],
    callers: dict[str, dict[str, str]],
) -> None:
    levels = _levels(table)
    routes = sorted(_routes(app.routes))
    assert sorted(levels) == routes, (
        "a route is missing from the table, or the table has an old one"
    )
    assert set(callers) <= set(grants)
    client = TestClient(app, raise_server_exceptions=False)
    wrong: list[str] = []
    for route in routes:
        method, path = route.split(" ")
        for caller, headers in callers.items():
            body = BODIES.get(path, {}) if method in {"POST", "PUT", "PATCH"} else None
            answer = client.request(method, path.format(**VALUES), headers=headers, json=body)
            code = answer.status_code
            # These would mean that the request ended before anyone asked for the key.
            assert code not in {404, 405, 422, 500}, f"{route} as {caller}: {code} {answer.text}"
            if code >= 400:
                wrong += [f"{route} as {caller}: {line}" for line in error_format.problems(answer)]
            got = str(code) if code in {401, 403} else IN
            if got != (expected := grants[caller][levels[route]]):
                wrong.append(f"{route} as {caller}: {got}, expected {expected}")
    assert not wrong, "\n".join(wrong)


@pytest.fixture
def open_gateway(monkeypatch):
    for name, value in {
        "AUTH_MODE": "api_key",
        "GATEWAY_ADMIN_BYPASS": False,
        "INTERNAL_SERVICE_API_KEY": KEYS["service"],
        "ORCHESTRATOR_ADMIN_API_KEY": KEYS["admin"],
        "ORCHESTRATOR_READONLY_API_KEY": KEYS["read"],
        "ORCHESTRATOR_API_KEYS": EXTRA_KEYS,
        "OIDC_SHARED_SECRET": SIGNING,
        "OIDC_ALLOWED_ALGORITHMS": ["HS256"],
        "OIDC_ISSUER_URL": "",
        "OIDC_AUDIENCE": "",
        "OIDC_ENFORCE_OPERATOR_ROUTES": True,
        "OIDC_OPERATOR_ROLE": "observe",
        "OIDC_REQUIRED_ROLE": "mutate",
        "API_RATE_LIMIT_PER_MINUTE": 0,
        "API_READ_RATE_LIMIT_PER_MINUTE": 0,
    }.items():
        monkeypatch.setattr(gateway_settings, name, value)
    # Behind the gateway: an orchestrator whose answer the gateway passes on as it is.
    behind = httpx.MockTransport(lambda _request: httpx.Response(409, json={"detail": "asked"}))
    monkeypatch.setattr(
        gateway_proxy,
        "create_internal_client",
        lambda timeout=0, **_: httpx.AsyncClient(transport=behind),
    )
    monkeypatch.setitem(gateway.app.state._state, "redis", None)
    monkeypatch.setitem(gateway.app.state._state, "redis_ready", False)
    return monkeypatch


def test_gateway_routes_with_every_kind_of_key(open_gateway) -> None:
    _check(gateway.app, GATEWAY, _grants(GATEWAY_GRANTS), _headers())


@pytest.mark.parametrize("mode", ["hybrid", "oidc"])
def test_gateway_routes_with_every_kind_of_token(open_gateway, mode) -> None:
    open_gateway.setattr(gateway_settings, "AUTH_MODE", mode)
    callers = {"none": {}, **_tokens()}
    if mode == "hybrid":
        callers |= _headers()
    _check(gateway.app, GATEWAY, _grants(GATEWAY_GRANTS), callers)


def test_a_key_opens_nothing_when_only_tokens_count(open_gateway) -> None:
    open_gateway.setattr(gateway_settings, "AUTH_MODE", "oidc")
    only_public = {"public": IN, "read": "401", "mutate": "401", "admin": "401"}
    grants = dict.fromkeys(_headers(), only_public)
    _check(gateway.app, GATEWAY, grants, _headers())


def test_orchestrator_routes_with_every_kind_of_key(monkeypatch) -> None:
    monkeypatch.setenv("AGENT_SERVICE_API_KEYS", f"STUDIO-01-PRODUCER={KEYS['agent']}")
    settings = dataclasses.replace(
        orchestrator.SETTINGS,
        admin_api_key=KEYS["admin"],
        internal_service_api_key=KEYS["service"],
        readonly_api_key=KEYS["read"],
        extra_api_keys=EXTRA_KEYS,
    )
    roles = settings.api_key_roles
    assert set(roles) == set(KEYS.values()) - {KEYS["wrong"]}
    # The guards were made with the keys of the process; give them these instead.
    match = orchestrator_auth._match_api_key
    monkeypatch.setattr(orchestrator_auth, "_match_api_key", lambda key, _roles: match(key, roles))

    # The guards run, the routes do not: no database, no model, nothing is spent.
    async def reached(**_kwargs: Any) -> JSONResponse:
        return JSONResponse({"reached": True})

    monkeypatch.setattr(routing, "run_endpoint_function", reached)
    # A body that does not fit is refused after the guards, so it counts as let in.
    app = _BodyErrorsAreFine(orchestrator.app)
    _check(app, ORCHESTRATOR, _grants(ORCHESTRATOR_GRANTS), _headers())  # type: ignore[arg-type]


class _BodyErrorsAreFine:
    """The app, with 422 turned into 200: FastAPI asks the guards before it checks a body."""

    def __init__(self, app: FastAPI) -> None:
        self.app, self.routes = app, app.routes

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        async def through(message: Any) -> None:
            if message.get("status") == 422:
                message = {**message, "status": 200}
            await send(message)

        await self.app(scope, receive, through)


def test_a_new_route_needs_a_line_in_the_table() -> None:
    app = FastAPI()

    @app.get("/v1/new")
    def new() -> None: ...

    with pytest.raises(AssertionError, match="missing from the table"):
        _check(app, {"public": DOCS}, _grants(GATEWAY_GRANTS), {"none": {}})
    app.mount("/more", FastAPI())
    with pytest.raises(AssertionError, match="unknown kind of route"):
        list(_routes(app.routes))

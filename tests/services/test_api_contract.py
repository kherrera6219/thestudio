"""Every public answer keeps its shape: fields may be added, never removed or retyped.

The real gateway calls the real orchestrator in this process, on a real PostgreSQL. Only the
outside world is fake: the models, the media provider, the render worker, object storage and
Redis. The shapes of the answers are compared with ``tests/contracts/*.json``, one file per
operation (``api_contract.py`` says how to read them).

After an intended change, store the new shapes and review the diff:

    UPDATE_API_CONTRACT=1 python -m pytest tests/services/test_api_contract.py
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import functools
import hashlib
import importlib
import json
import os
import sys
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "services"))

import api_contract as contract
import error_format
from test_studio_changes import NIGHT
from test_studio_crew import ADVICE, ART_BAD, ART_GOOD, GUIDE, MIX_ANSWER, PLAN, VERDICT
from test_studio_feature import _ChapterStudio, _feature
from test_studio_productions import GOOD_BRIEF, db, limited, pg_dsn  # noqa: F401
from test_studio_qc import GOOD
from test_studio_script import _model_script
from test_studio_shoot import _Provider, _registry, storage  # noqa: F401

from shared_runtime import audit_chain
from shared_runtime.version import VERSION

gateway = importlib.import_module("api_gateway.main")
gateway_health = importlib.import_module("api_gateway.health")
gateway_proxy = importlib.import_module("api_gateway.proxy")
gateway_settings = importlib.import_module("api_gateway.settings")
orchestrator = importlib.import_module("orchestrator.main")
_deps = importlib.import_module("orchestrator.routes._deps")
heartbeat_service = importlib.import_module("orchestrator.heartbeat_service")
readiness = importlib.import_module("orchestrator.readiness")
orchestrator_auth = importlib.import_module("orchestrator.auth")
bus = importlib.import_module("protocol_bus.mcp_server")
bus_producer = importlib.import_module("orchestrator.protocol_bus_producer")
health = importlib.import_module("orchestrator.llm_delegation.health")
llm = importlib.import_module("orchestrator.llm_delegation")
media = importlib.import_module("orchestrator.studio_generation")
models = importlib.import_module("orchestrator.models")
sample_script = importlib.import_module("orchestrator.studio.sample_script")
object_store = importlib.import_module("orchestrator.object_store")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
storage_shots = importlib.import_module("orchestrator.storage_shots")
storage_jobs = importlib.import_module("orchestrator.storage_jobs")
storage_core = importlib.import_module("orchestrator.storage_core")
database_setup = importlib.import_module("orchestrator.database_setup")
studio_render = importlib.import_module("orchestrator.studio_render")
render_client = importlib.import_module("orchestrator.render_client")

SAMPLES = ROOT / "tests" / "contracts"
UPDATE = "UPDATE_API_CONTRACT"
# Not an operation: what the gateway says about a path or a method it does not have.
UNKNOWN = "unknown_route.json"
# Operations that cannot have a sample, each with its reason.
EXEMPT: dict[str, str] = {}

ADMIN, MUTATE, READ, GUEST = "admin-key", "mutate-key", "read-key", "guest-key"
# Settings of the machine that runs the test must not show in the answers.
OUTSIDE = ("STUDIO_", "LLM_", "GEMINI_", "OPENAI_", "ANTHROPIC_", "XAI_", "ELEVENLABS_")
# Headers a player or a client that has to wait depends on.
HEADERS = ("accept-ranges", "content-range", "retry-after")
PRODUCTION = "/v1/productions/{production_id}"
# A slow step that is not waited for.
LATER = {"status": 202, "headers": {"Prefer": "respond-async"}}


class _Redis:
    """The few Redis commands the two services use."""

    def __init__(self) -> None:
        self.values: dict[str, Any] = {}
        self.entries: list[tuple[str, dict[str, str]]] = []

    async def ping(self) -> bool:
        return True

    async def get(self, key: str) -> Any:
        return self.values.get(key)

    async def set(self, key: str, value: Any, ex: int | None = None) -> None:
        self.values[key] = value

    async def incr(self, key: str) -> int:
        self.values[key] = self.values.get(key, 0) + 1
        return self.values[key]

    async def expire(self, *_args: Any, **_kwargs: Any) -> bool:
        return True

    async def xlen(self, _stream: str) -> int:
        return 0

    async def xadd(self, _stream: str, fields: dict[str, str], **_kwargs: Any) -> str:
        self.entries.append((f"{len(self.entries) + 1}-0", fields))
        return self.entries[-1][0]

    async def xread(self, streams: dict[str, str], **_kwargs: Any) -> list[Any]:
        """Everything so far, once; then nothing happens until the listener goes away."""
        (name, cursor) = next(iter(streams.items()))
        if cursor != "$":
            await asyncio.sleep(3600)
        return [(name, self.entries)]


class _Studio(_ChapterStudio):
    """The render worker, and the answers of every model by what it was asked for."""

    def __init__(self) -> None:
        super().__init__()
        self.answers: dict[str, Any] = {
            "studio producer intake": {
                "reply": "Lovely. How long?",
                "brief_updates": {k: v for k, v in GOOD_BRIEF.items() if k != "target_runtime_s"},
                "questions": [
                    {"question": "How long?", "options": ["90 s"], "impact": "Sets the price."}
                ],
            },
            "studio creative plan": PLAN,
            "studio style guide": GUIDE,
            "studio audience advice": ADVICE,
            "studio script writing": _model_script(dialogue="Home."),
            "studio script review": {"approved": True, "notes": ["Good."]},
            "studio own picture review": {"flags": [], "description": "A folded paper boat."},
            "studio art review": ART_GOOD,
            "studio creative qc": {"scores": GOOD, "issues": ["tiny flicker"], "fix": ""},
            "studio mix review": MIX_ANSWER,
            "studio director review": VERDICT,
        }

    async def model(self, **kwargs: Any) -> tuple[Any, str, str, str]:
        about = kwargs["call_context"]
        answer = self.answers.get(about, {"flags": []} if "rights review" in about else None)
        if about == "studio translation":
            answer = sample_script.answer("STUDIO-28-TITLES", about, kwargs["prompt"])
        if about == "studio publishing advice":
            answer = sample_script.answer("STUDIO-38-AUDIENCE", about, kwargs["prompt"])
        return answer, "gemini", "test", "r"

    async def version(self, _timeout_s: float) -> str:
        return VERSION


class _Api:
    """Calls the gateway and keeps the shape of each answer."""

    def __init__(self, client: httpx.AsyncClient, studio: _Studio, redis: _Redis) -> None:
        self.client = client
        self.studio = studio
        self.redis = redis
        self.seen: dict[str, dict[str, Any]] = {}
        self.unknown: dict[str, Any] = {}

    async def __call__(
        self,
        operation: str,
        case: str,
        *,
        status: int = 200,
        key: str | None = ADMIN,
        json: Any = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        **path: Any,
    ) -> Any:
        method, template = operation.split(" ")
        response = await self.client.request(
            method,
            template.format(**path),
            json=json,
            params=params,
            headers={**({"x-api-key": key} if key else {}), **(headers or {})},
        )
        assert response.status_code == status, (
            f"{operation} ({case}) answered {response.status_code}, not {status}: "
            f"{response.text[:500]}"
        )
        if status >= 400:
            assert (wrong := error_format.problems(response)) == [], (operation, case, wrong)
        cases = self.seen.setdefault(operation, {})
        assert case not in cases, f"{operation} already has a case named {case}"
        cases[case] = _sample(response)
        return response.json() if _is_json(response) else response.content

    async def step_ends(self, pid: str) -> None:
        """Wait for the step that the last call started, and see that it worked."""
        ended = await orchestrator.app.state.studio_tasks[pid]
        assert ended == {"status": "finished"}, ended

    async def run_ends(self, pid: str) -> None:
        """Wait for the production run that the last call started."""
        await orchestrator.app.state.studio_tasks[pid]


def _is_json(response: httpx.Response) -> bool:
    return response.headers.get("content-type", "").startswith("application/json")


def _sample(response: httpx.Response) -> dict[str, Any]:
    headers = [name for name in HEADERS if name in response.headers]
    return {
        "status": response.status_code,
        "content_type": response.headers.get("content-type"),
        **({"headers": headers} if headers else {}),
        # Media and plain text have no fields; only that something came.
        "body": contract.shape_of(response.json())
        if _is_json(response)
        else ("bytes" if response.content else "empty"),
    }


@pytest.fixture
def world(db, pg_dsn, storage, tmp_path, monkeypatch):
    """Both services wired together, with the outside world replaced."""
    for name in list(os.environ):
        if name.startswith(OUTSIDE):
            monkeypatch.delenv(name)
    monkeypatch.setenv("STUDIO_BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setenv("STUDIO_VIDEO_ROUTES", "")
    monkeypatch.setenv("OTEL_TRACING_ENABLED", "true")
    monkeypatch.setenv("APPROVAL_HMAC_SECRET", "seals the log")

    # The gateway: its own keys, and the orchestrator in place of the network.
    for name, value in {
        "AUTH_MODE": "api_key",
        "GATEWAY_ADMIN_BYPASS": False,
        "INTERNAL_SERVICE_API_KEY": "internal-key",
        "ORCHESTRATOR_ADMIN_API_KEY": ADMIN,
        "ORCHESTRATOR_READONLY_API_KEY": READ,
        "ORCHESTRATOR_API_KEYS": f"{MUTATE}=mutate,read;{GUEST}=guest",
        "API_RATE_LIMIT_PER_MINUTE": 100_000,
        "API_READ_RATE_LIMIT_PER_MINUTE": 100_000,
    }.items():
        monkeypatch.setattr(gateway_settings, name, value)

    def inside(timeout: float = 5, **_connections: Any) -> httpx.AsyncClient:
        within = httpx.ASGITransport(orchestrator.app, client=("gateway", 1))
        return httpx.AsyncClient(timeout=timeout, transport=within)

    monkeypatch.setattr(gateway_proxy, "create_internal_client", inside)
    monkeypatch.setattr(
        gateway_health,
        "httpx",
        SimpleNamespace(AsyncClient=inside, RequestError=httpx.RequestError),
    )

    # The orchestrator: the test database, and only the gateway's key opens it.
    settings = dataclasses.replace(
        orchestrator.SETTINGS,
        postgres_url=limited(pg_dsn),
        migration_postgres_url_override=pg_dsn,
        internal_service_api_key="internal-key",
        object_storage_enabled=True,
        protocol_bus_url="http://bus",
        protocol_bus_api_key=bus.MCP_API_KEY,
    )
    database_setup.ensure_db_schema(settings)
    with psycopg.connect(pg_dsn) as conn:
        conn.execute("TRUNCATE agent_runtime_heartbeats, agent_runtime_events")
    for guard, roles in (
        (_deps.MUTATION_AUTH, {"mutate", "admin", "worker"}),
        (_deps.INTERNAL_AUTH, {"internal", "admin", "worker"}),
        (_deps.MAINTENANCE_AUTH, {"maintenance", "admin"}),
    ):
        monkeypatch.setitem(
            orchestrator.app.dependency_overrides,
            guard,
            orchestrator_auth.require_roles(settings, roles),
        )
    redis = _Redis()
    for name, value in {
        "settings": settings,
        "redis": redis,
        "redis_ready": True,
        "db_ready": True,
        "db_message": None,
        "startup_lock": None,
        "envelope_validator": readiness.EnvelopeValidator.load(settings),
        "protocol_ready": True,
        "protocol_error": None,
        "db_error": None,
        "job_keeper": None,
        "studio_tasks": {},
        "maintenance_task": None,
    }.items():
        monkeypatch.setitem(orchestrator.app.state._state, name, value)
    monkeypatch.setitem(gateway.app.state._state, "redis", redis)
    monkeypatch.setitem(gateway.app.state._state, "redis_ready", True)

    # The protocol bus answers with its own route.
    monkeypatch.setitem(bus.app.state._state, "redis", redis)
    monkeypatch.setitem(bus.app.state._state, "redis_ready", True)
    monkeypatch.setattr(bus_producer, "_ask", _ask_the_bus)
    monkeypatch.setattr(readiness, "_probe_jaeger", lambda: True)

    # Models, media and object storage.
    studio = _Studio()
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    monkeypatch.setattr(render_client, "default_client", lambda: studio)
    studio.provider = _Provider()
    monkeypatch.setattr(media, "registry_for", lambda _vault: _registry(studio.provider))
    monkeypatch.setattr(health, "_provider_health_samples", defaultdict(list))
    monkeypatch.setattr(health, "_provider_open_until", {})
    for name, stand_in in {
        "object_storage_ready": lambda _s: True,
        "ensure_bucket": lambda _s: None,
        "list_stored": lambda _s: [
            object_store.Stored(k, len(v), hashlib.md5(v, usedforsecurity=False).hexdigest())
            for k, v in storage.items()
        ],
        "list_prefix": lambda _s, prefix: [
            (k, len(v)) for k, v in storage.items() if k.startswith(prefix)
        ],
        "delete_object": lambda _s, key: storage.pop(key, None),
        "put_file": lambda _s, key, path, content_type: storage.update(
            {key: Path(path).read_bytes()}
        ),
        "open_object": functools.partial(_open_object, storage),
    }.items():
        monkeypatch.setattr(object_store, name, stand_in)
    return SimpleNamespace(studio=studio, redis=redis, storage=storage, monkeypatch=monkeypatch)


def _ask_the_bus(_method: str, _url: str, *, headers: dict[str, Any], **_: Any) -> httpx.Response:
    return httpx.Response(200, json=asyncio.run(bus.lane_stats(x_api_key=headers["X-API-Key"])))


def _open_object(
    storage: dict[str, bytes], _settings: Any, key: str, byte_range=None, **_: Any
) -> Any:
    """Object storage as the store answers it, ranges included."""
    if key not in storage:
        return None
    body = storage[key]
    if byte_range is None:
        return object_store.OpenObject(iter([body]), len(body), None, "video/mp4")
    start, _, end = byte_range.removeprefix("bytes=").partition("-")
    if int(start) >= len(body):
        raise object_store.RangeNotSatisfiable(len(body))
    part = body[int(start) : int(end) + 1 if end else None]
    where = f"bytes {start}-{int(start) + len(part) - 1}/{len(body)}"
    return object_store.OpenObject(iter([part]), len(part), where, "video/mp4")


# ---------------------------------------------------------------------------
# What is asked
# ---------------------------------------------------------------------------


async def _from_idea_to_master(api: _Api) -> str:
    """One production through every public step, as the console does it."""
    made = await api("POST /v1/productions", "title only", status=201, json={"title": "Paper Boat"})
    pid = made["production_id"]
    on = functools.partial(api, production_id=pid)
    await on(f"GET {PRODUCTION}", "new draft")
    talk = f"POST {PRODUCTION}/producer"
    await on(talk, "answered by a model", json={"message": "A paper boat", "vault": {"k": "v"}})
    await on(talk, "answered with a pick", json={"message": "90 s", "answers": {"runtime": "90 s"}})
    await _look_and_cast(api, pid)
    lock = f"POST {PRODUCTION}/lock-brief"
    await on(lock, "refused without a rights review", status=409, json={"cost_cap_usd": 60})
    # The Producer's model asked for a length, and the pick may be worded in many ways.
    api.studio.answers["studio producer intake"] = {
        "reply": "90 seconds it is.",
        "brief_updates": {"target_runtime_s": 90},
    }
    await on(talk, "in the background", json={"message": "90 seconds"}, **LATER)
    await api.step_ends(pid)
    ready = await on(talk, "nothing left to ask", json={"message": "90 seconds"})
    assert ready["brief_issues"] == []
    check = f"POST {PRODUCTION}/rights-review"
    api.studio.answers["studio rights review"] = {
        "flags": [{"kind": "brand", "name": "A Real Soda", "reason": "a brand"}]
    }
    await on(check, "flagged", json={})
    del api.studio.answers["studio rights review"]
    await on(check, "in the background", json={}, **LATER)
    await api.step_ends(pid)
    await on(check, "clear", json={})
    await on(lock, "refused under the estimate", status=409, json={"cost_cap_usd": 1})
    locked = await on(lock, "locked", json={"cost_cap_usd": 60, "rights_override_note": "Mine."})
    await on(talk, "refused after the lock", status=409, json={"message": "more"})

    write = f"POST {PRODUCTION}/script"
    api.studio.answers["studio script review"] = {"approved": False, "notes": ["Slow."]}
    assert (await on(write, "needs a revision", json={}))["status"] == "needs_revision"
    api.studio.answers["studio script review"] = {"approved": True, "notes": ["Good."]}
    api.studio.answers["studio script rights review"] = {
        "flags": [{"kind": "brand", "name": "A Real Soda", "reason": "a brand"}]
    }
    assert (await on(write, "stopped by Legal", json={}))["status"] == "rights_blocked"
    del api.studio.answers["studio script rights review"]
    # Under a cap that the shot list passes, the script waits for a higher one.
    _set_cap(pid, 1)
    assert (await on(write, "over the cap", json={}))["status"] == "needs_approval"
    await on(f"GET {PRODUCTION}", "estimate waits")
    produce = f"POST {PRODUCTION}/produce"
    await on(produce, "refused while the estimate waits", status=409, json={})
    approve = f"POST {PRODUCTION}/approve-estimate"
    await on(approve, "refused under the estimate", status=409, json={"cost_cap_usd": 1})
    await on(approve, "raised", json={"cost_cap_usd": locked["cost_cap_usd"]})
    broken = storage_jobs.claim(
        orchestrator.SETTINGS, pid, "script", owner="another process", request={}
    )
    await on(f"GET {PRODUCTION}", "being written")
    storage_jobs.finish(orchestrator.SETTINGS, broken, "failed", error="The writer is ill.")
    await on(f"GET {PRODUCTION}", "a step that failed")
    await on(write, "in the background", json={}, **LATER)
    await api.step_ends(pid)
    assert (await on(write, "ready", json={}))["status"] == "ready"

    await _before_filming(api, pid)
    await on(f"POST {PRODUCTION}/draft", "refused without a clip", status=409)
    plan = await on(f"POST {PRODUCTION}/fix-plan", "nothing filmed yet", json={})
    assert plan["shots"] and plan["draft"] is None
    note = f"POST {PRODUCTION}/film-note"
    choose = f"POST {PRODUCTION}/shots/{{shot_id}}/choice"
    await on(note, "a note for every clip", json={"text": "More rain."})
    await on(note, "taken away", json={"text": ""})
    first = plan["shots"][0]["shot_id"]
    refused = {"choice": "accept"}
    await on(choose, "refused without a clip", status=409, json=refused, shot_id=first)
    await on(choose, "filmed anew", json={"choice": "refilm"}, shot_id=first)
    progress = f"GET {PRODUCTION}/produce"
    await on(progress, "not started")
    broken = storage_jobs.claim(orchestrator.SETTINGS, pid, "pipeline", owner="another process")
    storage_jobs.renew(orchestrator.SETTINGS, broken, step="filming the shots")
    await on(f"GET {PRODUCTION}", "being made")
    storage_jobs.finish(
        orchestrator.SETTINGS, broken, "interrupted", error="theStudio was shut down"
    )
    await on(f"GET {PRODUCTION}", "interrupted")
    stop = f"POST {PRODUCTION}/stop"
    await on(stop, "refused when nothing runs", status=409, json={})
    going = storage_jobs.claim(orchestrator.SETTINGS, pid, "pipeline", owner="another process")
    storage_jobs.renew(orchestrator.SETTINGS, going, step="filming the shots")
    await on(stop, "asked to stop", json={})
    await on(stop, "asked to stop now", json={"now": True})
    await on(f"GET {PRODUCTION}", "being stopped")
    storage_jobs.finish(orchestrator.SETTINGS, going, "stopped", error="it was stopped")
    await on(f"GET {PRODUCTION}", "stopped")
    await on(produce, "started", status=202, json={"vault": {"k": "v"}})
    await on(progress, "running")
    await api.run_ends(pid)
    done = await on(progress, "finished")
    assert done["status"] == "in_review", done
    assert (await on(f"POST {PRODUCTION}/draft", "made"))["asset_id"]
    await on(f"POST {PRODUCTION}/draft", "in the background", **LATER)
    await api.step_ends(pid)
    await on(produce, "refused in review", status=409, json={})
    await _reads(api, pid, "in review")
    await _media(api, pid)
    await _by_hand(api, pid)
    await _notes(api, pid)
    await on(f"POST {PRODUCTION}/review", "approved", json={"decision": "approve"})
    await _reads(api, pid, "delivered")
    await on(f"POST {PRODUCTION}/review", "refused twice", status=409, json={"decision": "approve"})
    clean = f"POST {PRODUCTION}/cleanup"
    await on(clean, "preview", json={})
    await on(clean, "done", json={"dry_run": False})
    return pid


def _set_cap(pid: str, cap: float) -> None:
    with sp.get_connection() as conn:
        conn.execute(
            "UPDATE productions SET cost_cap_usd = %s WHERE production_id = %s", (cap, pid)
        )


PICTURE = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"x" * 40).decode()


async def _look_and_cast(api: _Api, pid: str) -> None:
    """A person's own picture, a ready-made look and a series, before the brief is locked."""
    on = functools.partial(api, production_id=pid)
    offered = await api("GET /v1/studio/looks", "all of them")
    look = f"POST {PRODUCTION}/look"
    await on(look, "picked", json={"look_id": offered["looks"][0]["id"]})
    await on(look, "no such look", status=404, json={"look_id": "unheard-of"})
    await on(look, "the studio's own again", json={"look_id": ""})
    own = f"POST {PRODUCTION}/own-picture"
    body = {"kind": "product", "name": "Boat", "picture_base64": PICTURE}
    await on(own, "refused without the person's word", status=400, json=body)
    await on(own, "added", json={**body, "rights_confirmed": True})
    await on(own, "in the background", json={**body, "rights_confirmed": True}, **LATER)
    await api.step_ends(pid)
    series = f"POST {PRODUCTION}/series"
    await on(series, "joined", json={"series": "Harbor Tales"})
    await on(series, "left", json={"series": ""})
    cast = f"POST {PRODUCTION}/cast"
    await on(cast, "not in the library", status=404, json={"asset_id": "a1"})


async def _before_filming(api: _Api, pid: str) -> None:
    """A shot changed by hand, and its picture."""
    on = functools.partial(api, production_id=pid)
    shot = storage_shots.get_shot_plan(None, pid)[0]["shots"][0]["id"]
    edit = f"POST {PRODUCTION}/edit-shot"
    await on(edit, "changed", json={"shot_id": shot, "camera": "close-up"})
    await on(edit, "in the background", json={"shot_id": shot, "camera": "wide"}, **LATER)
    await api.step_ends(pid)
    await on(edit, "no such shot", status=404, json={"shot_id": "x", "camera": "wide"})
    draw = f"POST {PRODUCTION}/storyboard/generate"
    await on(draw, "one picture", json={"shot_ids": [shot]})
    await on(draw, "in the background", json={"shot_ids": [shot], "redraw": True}, **LATER)
    await api.step_ends(pid)
    await on(f"GET {PRODUCTION}/timeline", "refused before the first cut", status=409)


async def _by_hand(api: _Api, pid: str) -> None:
    """The finished cut changed by a person, and made in another language."""
    on = functools.partial(api, production_id=pid)
    timeline = f"{PRODUCTION}/timeline"
    rows = (await on(f"GET {timeline}", "a finished cut"))["items"]
    assert (await on(f"GET {PRODUCTION}/export/editors", "a finished cut")).startswith(b"PK")
    first = rows[0]["shot_id"]
    repair = f"POST {PRODUCTION}/repair-shot"
    wish = {"shot_id": first, "instruction": "make the lamp blue"}
    await on(repair, "changed", json=wish)
    await on(repair, "in the background", json=wish, **LATER)
    await api.step_ends(pid)
    await on(repair, "no such shot", status=404, json={**wish, "shot_id": "x"})
    language = f"POST {PRODUCTION}/language"
    await on(language, "subtitles", json={"language": "es"})
    await on(language, "in the background", json={"language": "es"}, **LATER)
    await api.step_ends(pid)
    await on(language, "no such language", status=404, json={"language": "xx"})
    publishing = f"POST {PRODUCTION}/publishing"
    await on(publishing, "suggested", json={"wish": "funnier"})
    await on(publishing, "in the background", json={}, **LATER)
    await api.step_ends(pid)
    await on(f"POST {timeline}", "missing shots", status=409, json={"items": rows[:1]})
    await on(f"POST {timeline}", "the studio's own cut", status=202, json={})
    await api.run_ends(pid)


async def _reads(api: _Api, pid: str, case: str) -> None:
    """Every answer that only reads the production."""
    for part in (
        "",
        "/acts",
        "/assets",
        "/bible",
        "/changes",
        "/creative-record",
        "/masters",
        "/status-sheet",
    ):
        await api(f"GET {PRODUCTION}{part}", case, production_id=pid)


async def _media(api: _Api, pid: str) -> None:
    masters = storage_assets.list_assets(None, pid, kind="master")
    on = functools.partial(api, production_id=pid, asset_id=masters[0]["asset_id"])
    await on(f"GET {PRODUCTION}/masters/{{asset_id}}/provenance", "a master")
    content = f"GET {PRODUCTION}/assets/{{asset_id}}/content"
    await on(content, "whole file")
    await on(content, "a range", status=206, headers={"Range": "bytes=2-5"})
    await on(content, "a range past the end", status=416, headers={"Range": "bytes=999-"})
    await api(f"GET {PRODUCTION}/assets", "one kind", production_id=pid, params={"kind": "master"})


async def _notes(api: _Api, pid: str) -> None:
    """Screening notes, the priced plan for them, and a new cut."""
    on = functools.partial(api, production_id=pid)
    review = f"POST {PRODUCTION}/review"
    await on(review, "refused without notes", status=409, json={"decision": "changes"})
    plan = f"POST {PRODUCTION}/changes"
    await on(plan, "refused before a review", status=409, json={})
    await on(
        review, "sent back", json={"decision": "changes", "notes": "Make the first shot night"}
    )
    await on(f"GET {PRODUCTION}/changes", "notes open")
    await on(f"POST {PRODUCTION}/produce", "refused while notes wait", status=409, json={})
    shot = storage_shots.get_shot_plan(None, pid)[0]["shots"][0]["id"]
    api.studio.answers["studio change plan"] = {
        "changes": [
            {**NIGHT, "shot": shot},
            {"kind": "look", "name": "Pip", "look": "a red paper boat", "change": "Red"},
            {"kind": "music", "music": "calmer", "change": "Calmer"},
        ],
        "not_possible": [{"note": "Add a dragon", "reason": "New shots cannot be added"}],
    }
    await on(plan, "in the background", json={}, **LATER)
    await api.step_ends(pid)
    planned = await on(plan, "planned", json={"notes": "And calmer music", "vault": {"k": "v"}})
    apply = f"POST {PRODUCTION}/apply-changes"
    await on(apply, "refused for an old plan", status=409, json={"plan_id": "chg-old"})
    await on(f"GET {PRODUCTION}/changes", "plan waiting")
    chosen = [i["id"] for i in planned["plan"]["items"] if i["kind"] != "music"]
    body = {"plan_id": planned["plan"]["id"], "items": chosen}
    await on(apply, "started", status=202, json=body)
    await api.run_ends(pid)
    done = await on(f"GET {PRODUCTION}/produce", "finished after changes")
    assert done["status"] == "in_review", done


async def _stopped_runs(api: _Api) -> None:
    """Runs that end in a question for the user, or in an error."""

    async def run(title: str, case: str) -> dict[str, Any]:
        pid = sp.create_production(None, title=title, brief=dict(GOOD_BRIEF))["production_id"]
        sp.lock_production_brief(None, pid, cost_estimate_usd=5, cost_cap_usd=40)
        shot = {"id": "s1", "description": "Pip sails", "duration_s": 6, "characters": ["Pip"]}
        storage_shots.replace_shot_plan(None, pid, [{"id": "sc1", "title": "One", "shots": [shot]}])
        on = functools.partial(api, production_id=pid)
        await on(f"POST {PRODUCTION}/produce", case, status=202, json={})
        await api.run_ends(pid)
        await on(f"GET {PRODUCTION}", case)
        await on(f"GET {PRODUCTION}/status-sheet", case)
        return await on(f"GET {PRODUCTION}/produce", case)

    studio = api.studio
    kept = dict(studio.answers)
    studio.answers["studio art review"] = ART_BAD
    stopped = await run("Six Fingers", "reference rejected")
    assert stopped["pipeline"]["status"] == "shoot_needs_decision", stopped
    studio.answers = {**kept, "studio creative qc": {"scores": {**GOOD, "safety": 2}}}
    assert (await run("Unsafe", "a shot escalated"))["qc"]["counts"]["escalate"] == 1
    studio.answers = kept

    async def down(_payload: dict[str, Any]) -> dict[str, Any]:
        raise render_client.RenderUnavailable("down")

    studio.keyframes = down
    failed = await run("No Worker", "the run failed")
    assert failed["pipeline"]["status"] == "failed", failed
    del studio.keyframes


async def _longer_scripts(api: _Api) -> None:
    """Research, a fact check, an outline and acts come only with some kinds of film."""
    kept = dict(api.studio.answers)
    api.studio.answers |= {
        "studio script writing": None,  # the studio's own draft fits any length
        "studio research": {
            "facts": [{"fact": "Paper floats", "source": "https://example.org"}],
            "cautions": ["Not for long"],
            "sources": [{"title": "Paper", "url": "https://example.org"}],
        },
        "studio fact check": {
            "claims": [{"shot": "s1", "claim": "Paper floats", "verdict": "supported"}]
        },
    }
    for case, over in {
        "an episode with facts": {"content_type": "explainer", "target_runtime_s": 600},
        "a feature in acts": {"tier": "feature", "target_runtime_s": 1800},
    }.items():
        brief = {**GOOD_BRIEF, **over}
        pid = sp.create_production(None, title=case, brief=brief)["production_id"]
        sp.lock_production_brief(None, pid, cost_estimate_usd=5, cost_cap_usd=5000)
        await api(f"POST {PRODUCTION}/script", case, production_id=pid, json={})
        await api(f"GET {PRODUCTION}", case, production_id=pid)
    api.studio.answers = kept


async def _a_feature(api: _Api, storage: dict[str, bytes]) -> None:
    pid = _feature(storage)
    await studio_render.run_render(None, pid, client=api.studio)
    await _reads(api, pid, "feature")
    on = functools.partial(api, production_id=pid)
    act = f"POST {PRODUCTION}/acts/{{act}}/review"
    await on(act, "approved", act=1, json={"decision": "approve"})
    await on(act, "refused without notes", act=2, status=409, json={"decision": "changes"})
    await on(act, "no such act", act=9, status=404, json={"decision": "approve"})
    await on(act, "act out of range", act=0, status=422, json={"decision": "approve"})
    await on(
        f"POST {PRODUCTION}/review", "acts still wait", status=409, json={"decision": "approve"}
    )
    await on(act, "sent back", act=2, json={"decision": "changes", "notes": "More rain"})
    await on(f"GET {PRODUCTION}/acts", "an act sent back")


OLD_ROWS = """
INSERT INTO productions (production_id, title) VALUES ('old-draft', 'Only a title');
INSERT INTO productions (
    production_id, title, status, target_runtime_s, brief_json, brief_locked_at,
    cost_estimate_usd, cost_cap_usd, cost_actual_usd, metadata_json, updated_at
) VALUES (
    'old-review', 'From an early version', 'in_review', 60,
    '{"logline": "A boat", "characters": [{"name": "Pip"}]}', NOW(), 10, 20, 3,
    '{"reviews": [{"decision": "changes", "notes": "Darker"}],
      "pipeline": {"status": "in_review"}, "qc": {"counts": {"pass": 1}},
      "render": {"masters": []}, "producer": {"reply": "Hello"}, "script": {"status": "ready"}}',
    '2026-12-20T00:00:00Z'
);
INSERT INTO production_scenes (scene_id, production_id, ordinal, title)
VALUES ('old-review:sc1', 'old-review', 1, 'One');
INSERT INTO production_shots (shot_id, production_id, scene_id, ordinal, description, duration_s)
VALUES ('old-review:s1', 'old-review', 'old-review:sc1', 1, 'Pip sails', 6);
INSERT INTO production_assets (asset_id, production_id, shot_id, kind, role, uri) VALUES
    ('old-clip', 'old-review', 'old-review:s1', 'video', 'clip', 's3://studio/old.mp4'),
    ('old-ref', 'old-review', NULL, 'image', 'character_ref', 's3://studio/old.png'),
    ('old-master', 'old-review', NULL, 'master', 'youtube', 's3://studio/old-master.mp4');
INSERT INTO production_takes (take_id, production_id, shot_id, take_number, asset_id, status)
VALUES ('old-take', 'old-review', 'old-review:s1', 1, 'old-clip', 'succeeded');
"""


async def _old_data(api: _Api) -> None:
    """Rows an early version wrote: no metadata, or records without the newer fields."""
    with sp.get_connection() as conn:
        conn.execute(OLD_ROWS)
    for pid, case in (("old-draft", "old draft"), ("old-review", "old production in review")):
        await _reads(api, pid, case)
        on = functools.partial(api, production_id=pid)
        await on(f"GET {PRODUCTION}/produce", case)
        await on(f"POST {PRODUCTION}/cleanup", case, json={})
    await api(
        f"POST {PRODUCTION}/review",
        "old master without provenance",
        status=409,
        production_id="old-review",
        json={"decision": "approve"},
    )
    await api(
        f"GET {PRODUCTION}/masters/{{asset_id}}/provenance",
        "old master",
        status=404,
        production_id="old-review",
        asset_id="old-master",
    )
    await api(
        f"GET {PRODUCTION}/assets/{{asset_id}}/content",
        "file is gone",
        status=404,
        production_id="old-review",
        asset_id="old-clip",
    )


async def _studio_wide(api: _Api) -> None:
    listed = "GET /v1/productions"
    assert (await api(listed, "all kinds of productions"))["count"] >= 6
    await api(listed, "one status", params={"status": "in_review", "limit": 5})
    await api(listed, "none", params={"status": "cancelled"})
    await api(listed, "unknown status", status=400, params={"status": "bogus"})
    await api(listed, "limit out of range", status=422, params={"limit": 0})
    make = "POST /v1/productions"
    await api(make, "with a brief", status=201, json={"title": "Two", "brief": GOOD_BRIEF})
    await api(make, "unknown tier", status=400, json={"title": "Two", "tier": "mega"})
    await api(listed, "short entries", params={"summary": True, "q": "paper", "limit": 2})
    await api(listed, "bad cursor", status=400, params={"cursor": "x"})
    refs = "GET /v1/studio/references"
    await api(refs, "newest")
    found = await api(refs, "search", params={"q": "pip", "kind": "character", "limit": 5})
    assert found["results"]
    draft = sp.create_production(None, title="Next one", brief=dict(GOOD_BRIEF))["production_id"]
    body = {"asset_id": found["results"][0]["asset_id"]}
    await api(f"POST {PRODUCTION}/cast", "used again", production_id=draft, json=body)
    await api(refs, "nothing found", params={"q": "zeppelin"})
    await api(refs, "unknown kind", status=422, params={"kind": "prop"})
    await api("GET /v1/studio/providers", "keys missing")
    await api("GET /v1/studio/spend", "no monthly cap")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("STUDIO_MEDIA_PROVIDER", "dry-run")
        await api("GET /v1/studio/providers", "dry run")
        patch.setenv("STUDIO_MONTHLY_CAP_USD", "500")
        await api("GET /v1/studio/spend", "with a monthly cap")
    await api("GET /v1/studio/benchmark", "no runs")
    await api("POST /v1/studio/benchmark", "first run", json={"label": "one"})
    await api("POST /v1/studio/benchmark", "compared with the last", json={"label": "two"})
    await api("POST /v1/studio/benchmark", "in the background", json={}, **LATER)
    await api.step_ends("studio")
    stop = "POST /v1/studio/benchmark/stop"
    await api(stop, "refused when none runs", status=409)
    going = storage_jobs.claim(orchestrator.SETTINGS, None, "benchmark", owner="another process")
    await api(stop, "asked to stop")
    storage_jobs.finish(orchestrator.SETTINGS, going, "stopped", error="it was stopped")
    await api("GET /v1/studio/benchmark", "two runs")


async def _trash(api: _Api, pid: str) -> None:
    """Export a film, move it to the trash and back, and delete one for good."""
    on = functools.partial(api, production_id=pid)
    assert (await on(f"GET {PRODUCTION}/export", "a delivered film")).startswith(b"PK")
    delete, restore = f"DELETE {PRODUCTION}", f"POST {PRODUCTION}/restore"
    for_good = f"POST {PRODUCTION}/delete-for-good"
    await on(for_good, "refused outside the trash", status=409)
    job = storage_jobs.claim(orchestrator.SETTINGS, pid, "pipeline", owner="another process")
    await on(delete, "refused at work", status=409)
    storage_jobs.finish(orchestrator.SETTINGS, job, "finished")
    await on(delete, "moved to the trash")
    await on(f"GET {PRODUCTION}", "in the trash", status=410)
    await on(f"GET {PRODUCTION}/export", "in the trash", status=410)
    listed = await api("GET /v1/productions", "the trash", params={"trash": True})
    assert listed["count"] == 1
    await on(restore, "taken back")
    extra = sp.create_production(None, title="Not wanted")["production_id"]
    on = functools.partial(api, production_id=extra)
    await on(delete, "a draft moved to the trash")
    await on(for_good, "deleted")
    await on(f"GET {PRODUCTION}", "deleted for good", status=410)
    await asyncio.gather(*orchestrator.app.state.deletion_tasks)


async def _activity_log(api: _Api, pid: str) -> None:
    listed = "GET /v1/audit"
    page = await api(listed, "newest first", params={"limit": 3})
    assert page["next_before"] and len(page["entries"]) == 3
    await api(listed, "next page", params={"limit": 3, "before": page["next_before"]})
    of_one = await api(listed, "one production", params={"production_id": pid})
    assert {e["production_id"] for e in of_one["entries"]} == {pid}
    found = await api(listed, "one action", params={"action": "film_approved"})
    assert [e["production_id"] for e in found["entries"]] == [pid]
    await api(listed, "nothing found", params={"action": "unheard-of"})
    await api(listed, "limit out of range", status=422, params={"limit": 0})
    await api(listed, "bad production id", status=400, params={"production_id": "bad id"})
    change = {"slot_id": "XAI-API-KEY", "provider": "xai", "change": "add", "stage": "started"}
    await api("POST /v1/audit/key-changes", "noted", status=201, json=change)
    assert (await api("GET /v1/audit/verify", "whole"))["state"] == "verified"
    exported = await api("GET /v1/audit/export", "a signed file")
    assert audit_chain.check_export(exported)["problems"] == []


async def _operations(api: _Api) -> None:
    for state in ("IDLE", "ACTIVE"):
        await heartbeat_service._upsert_agent_heartbeat(
            orchestrator.app,
            models.AgentHeartbeatUpsert(
                agent_id="STUDIO-01-PRODUCER",
                state=state,
                queue_depth=1,
                workload_pct=40,
                active_mission_ids=["old-review"],
                metadata={"source": "orchestrator-autofill"},
            ),
            emit_stream_event=True,
        )
    ops = "GET /v1/operations"
    for part in (
        "agent-events",
        "agent-integrations",
        "agents",
        "alerts",
        "events",
        "health",
        "summary",
    ):
        await api(f"{ops}/{part}", "running")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("STUDIO_COMPARE_TAKES", "sometimes")  # not a choice it has
        patch.setenv("STUDIO_COMPARE_TAKE", "all")  # not a setting
        await api(f"{ops}/settings", "two problems")
    await api(f"{ops}/events", "limit out of range", status=422, params={"limit": 0})
    state = "POST /v1/operations/alerts/{alert_id}/state"
    waiting = "productions-waiting-on-you"
    await api(state, "acknowledged", alert_id=waiting, json={"state": "acknowledged"})
    await api(state, "bad id", status=400, alert_id="..bad", json={"state": "acknowledged"})
    for path in ("/", "/health", "/metrics", "/readyz"):
        await api(f"GET {path}", "running", key=None)
    await _live_stream(api)

    # The same views while Redis, the database and the tracing are away.
    app = orchestrator.app
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(app.state._state, "redis_ready", False)
        patch.setitem(app.state._state, "db_ready", False)
        patch.setenv("OTEL_TRACING_ENABLED", "false")

        async def offline(_app: Any) -> tuple[bool, bool]:
            return False, False

        patch.setattr(readiness, "ensure_runtime_ready", offline)
        patch.setitem(gateway.app.state._state, "redis", None)
        patch.setitem(gateway.app.state._state, "redis_ready", False)
        for part in ("agents", "alerts", "health", "summary"):
            await api(f"{ops}/{part}", "stores away")
        await api(state, "stores away", status=503, alert_id=waiting, json={"state": "resolved"})
        await api("GET /v1/productions", "database away", status=503)
        await api("POST /v1/productions", "database away", status=503, json={"title": "x"})
        await api("GET /health", "stores away", key=None)
        await api("GET /readyz", "not ready", status=503, key=None)
        await api("GET /v1/stream/state", "redis away", status=503)


async def _live_stream(api: _Api) -> None:
    """Read the endless stream up to its first events, then hang up."""
    enough = asyncio.Event()
    start: dict[str, Any] = {}
    text = ""

    async def receive() -> dict[str, Any]:
        if not start:
            return {"type": "http.request", "body": b"", "more_body": False}
        await enough.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        nonlocal text
        if message["type"] == "http.response.start":
            start.update(message)
            return
        text += message.get("body", b"").decode()
        if text.count("event: state_event") >= 2:
            enough.set()

    path = "/v1/stream/state"
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [(b"x-api-key", READ.encode())],
        "client": ("test", 1),
        "server": ("gateway", 80),
    }
    task = asyncio.create_task(gateway.app(scope, receive, send))
    try:
        await asyncio.wait_for(enough.wait(), timeout=20)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    events: dict[str, list[Any]] = {}
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.setdefault(lines["event"], []).append(json.loads(lines["data"]))
    headers = {name.decode().lower(): value.decode() for name, value in start["headers"]}
    api.seen.setdefault(f"GET {path}", {})["connected"] = {
        "status": start["status"],
        "content_type": headers["content-type"],
        # The body is a stream of events: the shape of each event's data, by its name.
        "body": {name: contract.shape_of(data)[0] for name, data in sorted(events.items())},
    }


BODIES: dict[str, Any] = {
    "POST /v1/audit/key-changes": {"slot_id": "X", "change": "add", "stage": "started"},
    "POST /v1/maintenance/media-cleanup": {"enabled": True, "days": 30},
    "POST /v1/maintenance/restore": {"name": "studio-backup-20200101-000000"},
    "POST /v1/operations/alerts/{alert_id}/state": {"state": "resolved"},
    "POST /v1/productions": {"title": "x"},
    f"POST {PRODUCTION}/acts/{{act}}/review": {"decision": "approve"},
    f"POST {PRODUCTION}/apply-changes": {"plan_id": "chg-1"},
    f"POST {PRODUCTION}/approve-estimate": {"cost_cap_usd": 5},
    f"POST {PRODUCTION}/lock-brief": {"cost_cap_usd": 5},
    f"POST {PRODUCTION}/cast": {"asset_id": "a1"},
    f"POST {PRODUCTION}/shots/{{shot_id}}/choice": {"choice": "refilm"},
    f"POST {PRODUCTION}/edit-shot": {"shot_id": "s1", "camera": "wide"},
    f"POST {PRODUCTION}/language": {"language": "es"},
    f"POST {PRODUCTION}/own-picture": {
        "kind": "style",
        "picture_base64": "eA==",
        "rights_confirmed": True,
    },
    f"POST {PRODUCTION}/repair-shot": {"shot_id": "s1", "instruction": "make it blue"},
    f"POST {PRODUCTION}/producer": {"message": "hi"},
    f"POST {PRODUCTION}/review": {"decision": "approve"},
}
# The list of an unknown production's files is empty instead of a 404.
MISSING_IS = {f"GET {PRODUCTION}/assets": 200}
NO_BODY = {
    "POST /v1/studio/benchmark/stop",
    "POST /v1/maintenance/backup",
    "POST /v1/maintenance/diagnostics",
    "POST /v1/maintenance/prune-audit",
    f"POST {PRODUCTION}/draft",
    f"POST {PRODUCTION}/restore",
    f"POST {PRODUCTION}/delete-for-good",
    "POST /v1/maintenance/restore-test",
}


async def _errors(api: _Api) -> None:
    """The answers every operation has in common: no key, wrong key, bad body, not found."""
    ids = {"asset_id": "a1", "shot_id": "s1", "act": 1, "alert_id": "a1"}
    for op in sorted(contract.operations(gateway.app.openapi())):
        if not op.split(" ")[1].startswith("/v1/"):
            continue
        body = {"json": BODIES.get(op, {})} if op.startswith("POST") and op not in NO_BODY else {}
        call = functools.partial(api, op, **ids, **body)
        await call("no key", status=401, key=None, production_id="p1")
        needs_more = "/maintenance/" in op or op.startswith(("POST", "DELETE"))
        weak = READ if needs_more else GUEST
        await call("key without the role", status=403, key=weak, production_id="p1")
        if "{production_id}" in op:
            missing = MISSING_IS.get(op, 404)
            await call(contract.MISSING, status=missing, production_id="missing")
            await call("bad production id", status=400, production_id="bad.id")
        if body:
            bad = functools.partial(api, op, **ids, production_id="p1", json=["not an object"])
            await bad("bad body", status=422)

    # The orchestrator is away, or is still working when the gateway stops waiting.
    def unreachable(error: type[httpx.RequestError]) -> Any:
        def refuse(_request: httpx.Request) -> httpx.Response:
            raise error("refused")

        return lambda timeout=0, **_: httpx.AsyncClient(transport=httpx.MockTransport(refuse))

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(gateway_proxy, "create_internal_client", unreachable(httpx.ConnectError))
        for op in ("GET /v1/productions", "POST /v1/productions"):
            body = {"json": {"title": "x"}} if op.startswith("POST") else {}
            await api(op, "orchestrator away", status=502, **body)
        await api("GET /v1/operations/health", "orchestrator away")
        content = f"GET {PRODUCTION}/assets/{{asset_id}}/content"
        await api(content, "orchestrator away", status=502, production_id="p1", asset_id="a1")
        patch.setattr(gateway_proxy, "create_internal_client", unreachable(httpx.ReadTimeout))
        script = f"POST {PRODUCTION}/script"
        await api(script, "still working", status=504, production_id="p1", json={})
        patch.setattr(api.redis, "incr", lambda _key: asyncio.sleep(0, result=10**9))
        await api("GET /v1/productions", "too many requests", status=429)

    for case, method, path in (
        ("no such path", "GET", "/v1/nothing-here"),
        ("no such method", "DELETE", "/v1/productions"),
    ):
        answer = await api.client.request(method, path, headers={"x-api-key": ADMIN})
        assert error_format.problems(answer) == []
        api.unknown[case] = _sample(answer)


async def _maintenance(api: _Api) -> None:
    """Last, because a restore replaces the whole database."""
    state = orchestrator.app.state
    health._record_provider_health(provider="gemini", model="test", latency_ms=12, success=True)
    await api("POST /v1/maintenance/diagnostics", "report")
    await api("POST /v1/maintenance/prune-audit", "nothing that old", params={"retention_days": 90})
    backups, backup = "GET /v1/maintenance/backups", "POST /v1/maintenance/backup"
    restore = "POST /v1/maintenance/restore"
    upkeep, cleanup = "GET /v1/maintenance/upkeep", "/v1/maintenance/media-cleanup"
    await api(upkeep, "nothing ran yet")
    await api(f"GET {cleanup}", "nothing to delete")
    await api(f"POST {cleanup}", "switched on", json={"enabled": True, "days": 30})
    await api(backups, "none yet")
    await api(backup, "started", status=202)
    await api(backup, "already running", status=409)
    await state.maintenance_task
    made = await api(backups, "backed up")
    assert made["job"]["status"] == "finished", made
    await api("POST /v1/maintenance/restore-test", "started", status=202)
    await state.maintenance_task
    tested = await api(upkeep, "a tested backup")
    test = next(t for t in tested["tasks"] if t["task"] == "restore_test")
    assert test["error"] is None and test["result"]["name"] == made["backups"][0]["name"], test
    await api(restore, "started", status=202, json={"name": made["backups"][0]["name"]})
    await state.maintenance_task
    assert (await api(backups, "restored"))["job"]["status"] == "finished"
    after = await api("GET /v1/audit/verify", "after a restore")
    assert after["state"] == "verified", after
    pid = sp.list_productions(None)[0]["production_id"]
    shoot = storage_jobs.claim(orchestrator.SETTINGS, pid, "shoot", owner="another process")
    await api(restore, "a production is busy", status=409, json={"name": "x"})
    storage_jobs.finish(orchestrator.SETTINGS, shoot, "finished")
    await api.client.post(
        "/v1/maintenance/restore", json={"name": "../x"}, headers={"x-api-key": ADMIN}
    )
    await state.maintenance_task
    assert (await api(backups, "restore failed"))["job"]["status"] == "failed"


async def _ask_everything(world: Any) -> _Api:
    transport = httpx.ASGITransport(gateway.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://gateway") as client:
        api = _Api(client, world.studio, world.redis)
        pid = await _from_idea_to_master(api)
        await _stopped_runs(api)
        await _longer_scripts(api)
        await _a_feature(api, world.storage)
        await _old_data(api)
        await _studio_wide(api)
        await _activity_log(api, pid)
        await _trash(api, pid)
        await _operations(api)
        await _errors(api)
        await _maintenance(api)
        return api


# ---------------------------------------------------------------------------
# The tests
# ---------------------------------------------------------------------------


def _stored() -> dict[str, dict[str, Any]]:
    """The stored samples by operation."""
    files = [json.loads(p.read_text("utf-8")) for p in sorted(SAMPLES.glob("*.json"))]
    return {f["operation"]: f["cases"] for f in files if "operation" in f}


def _store(api: _Api) -> None:
    SAMPLES.mkdir(exist_ok=True)
    for old in SAMPLES.glob("*.json"):
        old.unlink()
    for op, cases in api.seen.items():
        _write(contract.file_name(op), {"operation": op, "cases": dict(sorted(cases.items()))})
    _write(UNKNOWN, {"cases": api.unknown})


def _write(name: str, content: dict[str, Any]) -> None:
    (SAMPLES / name).write_text(json.dumps(content, indent=1) + "\n", "utf-8", newline="\n")


def test_answers_keep_their_shape(world) -> None:
    api = asyncio.run(_ask_everything(world))
    if os.environ.get(UPDATE) == "1":
        assert not os.environ.get("CI"), f"{UPDATE} is for your own machine; CI only compares"
        _store(api)
    stored = {**_stored(), "unknown route": json.loads((SAMPLES / UNKNOWN).read_text())["cases"]}
    current = {**api.seen, "unknown route": api.unknown}
    problems = [
        f"{op}: {line}"
        for op in sorted({*stored, *current})
        for line in contract.sample_breaks(stored.get(op, {}), current.get(op, {}))
    ]
    assert not problems, (
        "the public API changed for its callers:\n  "
        + "\n  ".join(problems)
        + f"\nIf that is intended, run {UPDATE}=1 pytest {Path(__file__).name} and review the diff."
    )


def test_every_operation_has_samples() -> None:
    assert contract.coverage_gaps(gateway.app.openapi(), _stored(), EXEMPT) == []


def test_a_new_operation_needs_a_sample() -> None:
    schema = {"paths": {"/v1/x/{production_id}": {"get": {}}, "/plain": {"get": {}}}}
    ok = {
        "a": {"status": 200},
        "b": {"status": 401},
        "c": {"status": 403},
        contract.MISSING: {"status": 404},
    }
    both = {"GET /v1/x/{production_id}": ok, "GET /plain": {"a": {"status": 204}}}
    assert contract.coverage_gaps(schema, both, {}) == []
    gaps = contract.coverage_gaps(schema, {"GET /gone": ok}, {"GET /plain": "a stream"})
    assert gaps == [
        "GET /gone: is not in the OpenAPI description",
        "GET /v1/x/{production_id}: has no sample of a 401",
        "GET /v1/x/{production_id}: has no sample of a 403",
        "GET /v1/x/{production_id}: has no sample of a production that does not exist",
        "GET /v1/x/{production_id}: has no sample of a success",
    ]


def test_shapes_cover_every_item() -> None:
    shape = contract.shape_of(
        {
            "n": 1,
            "ok": True,
            "none": [],
            "items": [{"id": "a", "cost": 1.5}, {"id": None, "note": {"x": 1}}, {"id": "c"}],
            "mixed": [None, {"a": 1}, "x"],
            "shot_costs": {"s1": 1, "s2": None},
        }
    )
    assert shape == {
        "n": "number",
        "ok": "boolean",
        "none": [],
        "items": [{"id": "null|string", "cost?": "number", "note?": {"x": "number"}}],
        "mixed": [{"$any": ["null|string", {"a": "number"}]}],
        "shot_costs": {"$each": "null|number"},
    }


@pytest.mark.parametrize(
    ("was", "now", "found"),
    [
        ({"a": 1}, {"a": 2.5, "b": "new"}, ""),
        ({"a": [{"b": 1}, {"b": None}]}, {"a": [{"b": 1, "c": 2}]}, ""),
        ({"a": []}, {"a": [1]}, ""),
        ({"a": 1}, {}, "a: is gone"),
        ({"a": 1}, {"a": "1"}, "a: number is gone, it is now string"),
        ({"a": 1}, {"a": None}, "a: number is gone, it is now null"),
        ({"a": None}, {"a": 1}, "a: null is gone, it is now number"),
        ({"a": [1]}, {"a": [1, None]}, "a[]: can now be null, it was number"),
        ({"a": [1]}, {"a": []}, "a: the list is empty, it had items"),
        ({"a": [{"b": 1}]}, {"a": [{"b": 1}, {}]}, "a[].b: is now sometimes missing"),
        ({"a": {"b": 1}}, {"a": ["b"]}, "a: object is gone, it is now array"),
        ({"redos": {"s1": 1}}, {"redos": {"s9": "1"}}, "redos.*: number is gone"),
        ({"redos": {"s1": 1}}, {"redos": {}}, "redos: is empty, it had entries"),
        ([{"a": 1}, None], [{"b": 1}], "[].a: is gone"),
    ],
)
def test_only_changes_that_break_a_caller_count(was: Any, now: Any, found: str) -> None:
    problems = contract.breaks(contract.shape_of(was), contract.shape_of(now))
    assert (not problems) if not found else problems[0].startswith(found), problems


def test_status_headers_and_cases_count_too() -> None:
    def case(**over: Any) -> dict[str, Any]:
        return {"status": 200, "content_type": "video/mp4", "body": "bytes", **over}

    stored = {"a": case(headers=["accept-ranges"]), "gone": case()}
    now = {"a": case(status=206, content_type="text/plain"), "new": case()}
    assert contract.sample_breaks(stored, stored) == []
    assert contract.sample_breaks(stored, now) == [
        "a: status is 206, it was 200",
        "a: content_type is text/plain, it was video/mp4",
        "a: header accept-ranges is gone",
        "gone: is stored, but the test no longer asks for it",
        "new: has no stored sample",
    ]

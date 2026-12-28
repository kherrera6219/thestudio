"""Every error answer has a code, a plain message, a next step and the request's id.

The failures that every route shares are asked of every route elsewhere, with the same check
(``error_format.py``): ``test_api_contract.py`` for the gateway in front of the real
orchestrator, ``tests/security/test_route_access.py`` for each kind of key on both services.
"""

from __future__ import annotations

import asyncio
import importlib
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import error_format
import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from shared_runtime import api_errors
from shared_runtime.api_error_answers import ApiProblem
from shared_runtime.errors import ErrorCategory, FactoryError

ROOT = Path(__file__).resolve().parents[2]
gateway = importlib.import_module("api_gateway.main")
gateway_proxy = importlib.import_module("api_gateway.proxy")
gateway_settings = importlib.import_module("api_gateway.settings")
stream_helpers = importlib.import_module("api_gateway.stream_helpers")
orchestrator = importlib.import_module("orchestrator.main")
readiness = importlib.import_module("orchestrator.readiness")
shared = importlib.import_module("orchestrator.routes.productions._shared")
job_keeper = importlib.import_module("orchestrator.job_keeper")
storage_jobs = importlib.import_module("orchestrator.storage_jobs")
storage_spend = importlib.import_module("orchestrator.storage_spend")
studio_jobs = importlib.import_module("orchestrator.studio_jobs")
studio_render = importlib.import_module("orchestrator.studio_render")
render_client = importlib.import_module("orchestrator.render_client")
media_providers = importlib.import_module("orchestrator.studio.media_providers")

HEAD = {"x-api-key": "internal-key"}


@pytest.fixture(params=["gateway", "orchestrator"])
def service(request, monkeypatch) -> Any:
    """Each service, with room for a route of the test's own."""
    main = {"gateway": gateway, "orchestrator": orchestrator}[request.param]
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "api_key")
    monkeypatch.setattr(gateway_settings, "INTERNAL_SERVICE_API_KEY", "internal-key")
    monkeypatch.setattr(main.app.router, "routes", list(main.app.router.routes))
    return main.app


def _raising(app: Any, exc: BaseException) -> httpx.Response:
    @app.post("/v1/test/raise")
    async def fail(body: dict[str, Any]) -> None:
        raise exc

    return TestClient(app, raise_server_exceptions=False).post("/v1/test/raise", json={})


def _code(answer: httpx.Response, status: int) -> str:
    assert answer.status_code == status, answer.text
    assert error_format.problems(answer) == []
    return str(answer.json()["error"]["code"])


def test_errors_that_no_route_made(service, monkeypatch) -> None:
    client = TestClient(service, raise_server_exceptions=False)
    assert _code(client.get("/v1/nothing-here"), 404) == "route_not_found"
    wrong_way = client.delete("/health")
    assert _code(wrong_way, 405) == "method_not_allowed"
    assert wrong_way.headers["allow"] == "GET"
    big = client.post("/v1/productions", content=b"x" * 3_000_000, headers=HEAD)
    assert _code(big, 413) == "request_too_large"
    assert "2 MB" in big.json()["error"]["message"]


def test_a_failure_nobody_foresaw_says_nothing_about_itself(service, caplog) -> None:
    with caplog.at_level("INFO"):
        answer = _raising(service, RuntimeError("host=db password=hunter2"))
    assert _code(answer, 500) == "unexpected"
    assert "hunter2" not in answer.text
    assert answer.json()["detail"] == "Internal Server Error"
    assert answer.headers["cache-control"] == "no-store"
    # The person can say which request it was, and the log has that id.
    assert f"request_id={answer.json()['error']['request_id']}" in caplog.text


def test_wrong_fields_are_named_and_what_was_sent_is_not_repeated(service) -> None:
    @service.post("/v1/test/fields")
    async def fields(title: str, count: int) -> None: ...

    client = TestClient(service)
    answer = client.post("/v1/test/fields?count=my-secret-words")
    assert _code(answer, 422) == "invalid_request"
    error = answer.json()["error"]
    assert error["message"].startswith("title: Field required; count: ")
    assert "my-secret-words" not in error["message"]
    assert isinstance(answer.json()["detail"], list)  # as before


def test_the_callers_own_request_id_comes_back(service) -> None:
    client = TestClient(service)
    answer = client.get("/v1/nothing-here", headers={"x-request-id": "my-run-7"})
    assert answer.json()["error"]["request_id"] == "my-run-7"


def test_a_code_never_leaves_its_status(service) -> None:
    """An error passed on with another status than its code has gets the general code."""
    busy = storage_jobs.JobBusy("a shoot is running")
    problem = HTTPException(status_code=503, detail="not now")
    problem.__cause__ = busy
    assert _code(_raising(service, problem), 503) == "service_unavailable"


def test_an_error_may_bring_its_own_next_step(service) -> None:
    answer = _raising(service, ApiProblem(409, {"a": 1}, code="stopped", next_step="Do this."))
    assert _code(answer, 409) == "stopped"
    assert answer.json()["error"]["next_step"] == "Do this."


@pytest.mark.parametrize(
    ("exc", "status", "code"),
    [
        (storage_jobs.JobBusy("a shoot is running"), 409, "production_busy"),
        (storage_spend.SpendRefused("over the cap", scope="monthly"), 409, "spend_cap_reached"),
        (LookupError("production not found"), 404, "not_found"),
    ],
)
def test_the_studios_own_errors_keep_their_code(monkeypatch, exc, status, code) -> None:
    async def ready(_app: Any) -> tuple[bool, bool]:
        return True, True

    def fail(_settings: Any) -> None:
        raise exc

    monkeypatch.setattr(readiness, "ensure_db_ready", ready)
    request = SimpleNamespace(app=orchestrator.app)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(shared.call(request, fail))
    found = api_errors.code_of(caught.value.status_code, caught.value.__cause__)
    assert (caught.value.status_code, found) == (status, code)


@pytest.mark.parametrize(
    ("exc", "code"),
    [
        (job_keeper.ShuttingDown("bye"), "shutting_down"),
        (studio_jobs.StorageUnavailable("away"), "media_store_unavailable"),
        (render_client.RenderUnavailable("away"), "render_worker_unavailable"),
        (render_client.UnreadableMedia("broken"), "render_failed"),
        (media_providers.ProviderNotCharged("quota"), "provider_failed"),
        (media_providers.ProviderMissing("no key"), "provider_not_set_up"),
    ],
)
def test_errors_of_the_work_have_a_code(exc, code) -> None:
    assert api_errors.code_of(api_errors.CODES[code].status, exc) == code


def test_the_database_going_away_says_when_to_try_again() -> None:
    app = orchestrator.app
    kept = list(app.router.routes)
    try:
        answer = _raising(app, orchestrator.DatabaseFailure("host=db refused"))
        assert _code(answer, 503) == "database_unavailable"
        assert answer.headers["retry-after"] == "5" and "host=db" not in answer.text
        structured = FactoryError(
            category=ErrorCategory.STORAGE,
            component="C",
            operation="O",
            user_message="The file could not be opened.",
            recovery_action="Close it elsewhere.",
        )
        app.router.routes[:] = kept
        answer = _raising(app, structured)
        assert _code(answer, 400) == "bad_request"
        error = answer.json()["error"]
        assert (error["message"], error["next_step"]) == (
            "The file could not be opened.",
            "Close it elsewhere.",
        )
    finally:
        app.router.routes[:] = kept


def _behind(monkeypatch, answer: httpx.Response) -> None:
    transport = httpx.MockTransport(lambda _request: answer)
    monkeypatch.setattr(
        gateway_proxy,
        "create_internal_client",
        lambda timeout=0, **_: httpx.AsyncClient(transport=transport),
    )
    monkeypatch.setattr(gateway_settings, "INTERNAL_SERVICE_API_KEY", "internal-key")
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "api_key")


ERROR = {"code": "stopped", "message": "It was stopped.", "next_step": "Go on.", "request_id": "r"}
BROKEN = {"code": "unexpected", "message": "m", "next_step": "n", "request_id": "r"}


@pytest.mark.parametrize(
    ("status", "body", "expected", "code", "detail"),
    [
        (409, {"detail": "stopped", "error": ERROR}, 409, "stopped", "stopped"),
        # An orchestrator of the version before, or something else in its place.
        (409, {"detail": "busy"}, 409, "not_possible_now", "busy"),
        (409, {"detail": "busy", "error": {"code": "new-code"}}, 409, "not_possible_now", "busy"),
        (503, "a proxy's own page", 503, "service_unavailable", "orchestrator unavailable"),
        (401, {"detail": "no"}, 502, "internal_key_rejected", None),
        (
            500,
            {"detail": "Internal Server Error", "error": BROKEN},
            502,
            "service_failed",
            "orchestrator internal write failed",
        ),
    ],
)
def test_the_gateway_passes_on_what_the_orchestrator_says(
    monkeypatch, status, body, expected, code, detail
) -> None:
    kind = {"text": body} if isinstance(body, str) else {"json": body}
    _behind(monkeypatch, httpx.Response(status, **kind))
    answer = TestClient(gateway.app).post("/v1/productions/p1/stop", json={}, headers=HEAD)
    assert _code(answer, expected) == code
    if detail:
        assert answer.json()["detail"] == detail
    if code == "stopped":
        assert answer.json()["error"]["next_step"] == "Go on."


def test_files_that_cannot_be_sent_say_why(monkeypatch) -> None:
    gone = {"detail": "x is in the trash", "error": {**ERROR, "code": "production_deleted"}}
    client = TestClient(gateway.app)
    for path in ("export", "assets/a1/content"):
        _behind(monkeypatch, httpx.Response(410, json=gone))
        answer = client.get(f"/v1/productions/p1/{path}", headers=HEAD)
        assert _code(answer, 410) == "production_deleted"
        assert answer.json()["detail"] == "x is in the trash"
        _behind(monkeypatch, httpx.Response(500, text="boom"))
        answer = client.get(f"/v1/productions/p1/{path}", headers=HEAD)
        assert _code(answer, 502) == "service_failed"


def test_the_live_stream_uses_the_format_too(monkeypatch) -> None:
    class Broken:
        async def xread(self, **_kwargs: Any) -> None:
            raise OSError("gone")

    counter = SimpleNamespace(labels=lambda **_: SimpleNamespace(inc=lambda: None))

    async def first_two() -> list[str]:
        events = stream_helpers.state_stream_sse_generator(
            Broken(),
            mission_id=None,
            include_agent_events=True,
            last_event_id=None,
            intake_stream="i",
            state_stream="s",
            live_stream_count=1,
            live_stream_block_ms=100,
            live_stream_keepalive_seconds=1,
            live_stream_events=counter,
            live_stream_errors=counter,
            request_id="req-1",
        )
        return [await anext(events), await anext(events)]

    event = asyncio.run(first_two())[1]
    assert event.startswith("event: stream_error\n")
    assert '"detail":"stream read failure"' in event
    assert '"code":"live_updates_unavailable"' in event and '"request_id":"req-1"' in event


def test_the_list_of_codes_is_whole() -> None:
    for status, code in api_errors.BY_STATUS.items():
        assert api_errors.CODES[code].status == status
    for code, entry in api_errors.CODES.items():
        assert re.fullmatch(r"[a-z]+(_[a-z]+)*", code)
        for words in (entry.message, entry.next_step):
            assert words[0].isupper() and words.endswith("."), code
    sources = [*(ROOT / "services").rglob("*.py"), *(ROOT / "shared_runtime").glob("*.py")]
    text = "\n".join(path.read_text("utf-8") for path in sources if path.name != "api_errors.py")
    named = set(re.findall(r'\b(?:api_)?code\s*=\s*"([a-z_]+)"', text))
    assert set(api_errors.CODES) - named - set(api_errors.BY_STATUS.values()) == set()


def test_the_document_has_every_code() -> None:
    script = ROOT / "scripts" / "generate_error_codes.py"
    done = subprocess.run([sys.executable, script, "--check"], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout

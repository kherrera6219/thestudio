"""The described answers against the real ones: recorded, old, odd, and much too long.

``test_api_contract.py`` asks every operation of both services, old productions included, with
``FAIL_ON_MISFIT`` on, so an answer that its model does not describe fails there first.
"""

from __future__ import annotations

import importlib
import json
from itertools import chain
from pathlib import Path
from typing import Any

import api_contract as contract
import httpx
import pytest
from fastapi import APIRouter, FastAPI, Response
from fastapi.testclient import TestClient
from pydantic import TypeAdapter, ValidationError

from shared_runtime import api_answers
from shared_runtime.api_models import (
    ANSWERS,
    FILES,
    PUBLIC,
    STARTED,
    StepStarted,
    internal_operation,
)

ROOT = Path(__file__).resolve().parents[2]
gateway = importlib.import_module("api_gateway.main")
gateway_proxy = importlib.import_module("api_gateway.proxy")
gateway_settings = importlib.import_module("api_gateway.settings")
orchestrator = importlib.import_module("orchestrator.main")

MASTERS = "GET /v1/productions/{production_id}/masters"
OLD = {
    "production_id": "p1",
    "status": "in_review",
    "masters": [],
    "thumbnail": None,
    "render": {},
    "reviews": [],
    "final_review": None,
}


def test_every_operation_has_an_answer() -> None:
    described = {*ANSWERS, *FILES}
    assert not set(ANSWERS) & set(FILES)
    assert contract.operations(gateway.app.openapi()) == described


def _success(schema: dict[str, Any], operation: str) -> tuple[str, Any]:
    method, path = operation.split(" ")
    responses = schema["paths"][path][method.lower()]["responses"]
    status = next(s for s in responses if s.startswith("2"))
    return status, responses[status]["content"]


def test_both_descriptions_say_the_same() -> None:
    public, internal = gateway.app.openapi(), orchestrator.app.openapi()
    for operation in {*ANSWERS, *FILES} - PUBLIC:
        behind = internal_operation(operation)
        assert behind is not None
        assert _success(public, operation) == _success(internal, behind), operation
    for schema in (public, internal):
        known = {f"#/components/schemas/{name}" for name in schema["components"]["schemas"]}
        assert set(_refs(schema)) <= known
        for path in schema["paths"].values():
            for operation in path.values():
                error = operation["responses"]["default"]["content"]["application/json"]
                assert error["schema"] == {"$ref": "#/components/schemas/ErrorAnswer"}


def _refs(node: Any) -> list[str]:
    if isinstance(node, list):
        return list(chain.from_iterable(map(_refs, node)))
    if not isinstance(node, dict):
        return []
    own = [node["$ref"]] if isinstance(node.get("$ref"), str) else []
    return own + list(chain.from_iterable(map(_refs, node.values())))


# ---------------------------------------------------------------------------
# The recorded answers
# ---------------------------------------------------------------------------


def _values(shape: Any, *, full: bool) -> list[Any]:
    """Values of a recorded shape: every type it had, with and without what may be missing."""
    if isinstance(shape, str):
        of = {"string": "x", "number": 1, "boolean": True, "null": None}
        return [of[name] for name in shape.split("|")]
    if isinstance(shape, list):
        return [[v for part in shape for v in _values(part, full=full)]]
    if contract.ANY in shape:
        return [v for part in shape[contract.ANY] for v in _values(part, full=full)]
    if contract.EACH in shape:
        return [{f"k{n}": v for n, v in enumerate(_values(shape[contract.EACH], full=full))}]
    kept = {k.rstrip("?"): s for k, s in shape.items() if full or not k.endswith("?")}
    choices = {k: _values(s, full=full) for k, s in kept.items()}
    longest = max(map(len, choices.values()), default=1)
    return [{k: v[n % len(v)] for k, v in choices.items()} for n in range(longest)]


@pytest.mark.parametrize("operation", sorted(ANSWERS))
def test_every_recorded_answer_fits(operation) -> None:
    recorded = json.loads(
        (ROOT / "tests" / "contracts" / contract.file_name(operation)).read_text("utf-8")
    )
    tried = 0
    for name, case in recorded["cases"].items():
        if case["status"] >= 300:
            continue
        started = operation in STARTED and case["status"] == 202
        adapter = TypeAdapter(StepStarted if started else ANSWERS[operation])
        for value in (v for full in (True, False) for v in _values(case["body"], full=full)):
            tried += 1
            try:
                adapter.validate_python(value, strict=True)
            except ValidationError as exc:
                # A shape has no values, so it can't say which of the known words it was. JSON
                # has one kind of number, and the shape keeps no more than that.
                wrong = [e for e in exc.errors() if e["type"] != "literal_error"]
                assert not wrong, (name, wrong[:3])
    assert tried


# ---------------------------------------------------------------------------
# Answers that do not fit
# ---------------------------------------------------------------------------


@pytest.fixture
def ask(monkeypatch) -> Any:
    """The gateway in front of an orchestrator that answers what the test says."""
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "api_key")
    monkeypatch.setattr(gateway_settings, "INTERNAL_SERVICE_API_KEY", "internal-key")
    monkeypatch.setattr(api_answers, "_noted", {})
    monkeypatch.setattr(api_answers, "_rests_until", {})
    said: dict[str, Any] = {}
    behind = httpx.MockTransport(lambda _request: httpx.Response(200, json=said["body"]))
    monkeypatch.setattr(
        gateway_proxy,
        "create_internal_client",
        lambda timeout=0, **_: httpx.AsyncClient(transport=behind),
    )
    client = TestClient(gateway.app, raise_server_exceptions=False)

    def masters(body: Any) -> httpx.Response:
        said["body"] = body
        return client.get("/v1/productions/p1/masters", headers={"x-api-key": "internal-key"})

    return masters


ODD = [
    # A first version kept less, and some of it in another form.
    pytest.param({"production_id": "p1", "masters": []}, "status: missing", id="fields missing"),
    pytest.param({**OLD, "render": {"duration_s": "61 s"}}, "render.duration_s", id="a text"),
    pytest.param({**OLD, "render": None}, "render: dict_type", id="null for an object"),
    pytest.param({**OLD, "reviews": {"0": "Pip's secret"}}, "reviews: list_type", id="an object"),
    pytest.param([], "the answer: dict_type", id="a list"),
]


@pytest.mark.usefixtures("stand_in_answers")
@pytest.mark.parametrize(("body", "noted"), ODD)
def test_an_odd_answer_is_noted_and_served_as_it_is(ask, caplog, body, noted) -> None:
    answer = ask(body)
    assert (answer.status_code, answer.json()) == (200, body)
    assert f"{MASTERS} does not answer as described" in caplog.text
    assert noted in caplog.text and "Pip's secret" not in caplog.text


def test_in_the_tests_an_odd_answer_fails(ask) -> None:
    assert ask({**OLD, "render": None}).status_code == 500


def test_fields_nobody_described_are_kept(ask, caplog) -> None:
    body = {
        **OLD,
        "new": {"x": 1.0},
        "render": {"from_2026": True},
        "reviews": [{"decision": "approve", "notes": "", "mood": None}],
    }
    answer = ask(body)
    assert answer.json() == body
    assert "does not answer" not in caplog.text


@pytest.mark.usefixtures("stand_in_answers")
def test_the_same_misfit_is_noted_once_in_a_while(ask, caplog, monkeypatch) -> None:
    monkeypatch.setattr(api_answers, "REST", 0.0)
    for _ in range(3):
        ask({**OLD, "render": None})
    assert caplog.text.count("does not answer as described: render") == 1
    ask({**OLD, "reviews": None})
    assert "does not answer as described: reviews" in caplog.text
    monkeypatch.setattr(api_answers, "QUIET_SECONDS", 0.0)
    ask({**OLD, "render": None})
    assert caplog.text.count("does not answer as described: render") == 2


@pytest.mark.usefixtures("stand_in_answers")
def test_checking_a_long_film_never_takes_much_of_the_time(monkeypatch) -> None:
    """A check of 30 ms is followed by 600 ms without one, so it stays under 5%."""
    clock = {"now": 100.0}
    checks: list[float] = []

    def slow(_operation: str, _answer: Any) -> list[str]:
        checks.append(clock["now"])
        clock["now"] += 0.03
        return []

    monkeypatch.setattr(api_answers, "misfits", slow)
    monkeypatch.setattr(api_answers.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(api_answers, "_rests_until", {})
    for _ in range(400):  # a page that asks every 10 ms for 4 s
        api_answers.check(MASTERS, OLD)
        clock["now"] += 0.01
    assert 5 <= len(checks) <= 8
    assert len(checks) * 0.03 < 0.05 * (clock["now"] - 100.0)


@pytest.mark.usefixtures("stand_in_answers")
def test_a_check_that_breaks_does_not_break_the_answer(monkeypatch, caplog) -> None:
    def broken(*_args: Any) -> list[str]:
        raise RecursionError

    monkeypatch.setattr(api_answers, "misfits", broken)
    monkeypatch.setattr(api_answers, "_rests_until", {})
    api_answers.check(MASTERS, OLD)
    assert "could not be compared" in caplog.text


def test_a_key_of_the_answer_that_is_not_a_field_name_stays_out_of_the_log() -> None:
    operation = "GET /v1/productions/{production_id}/produce"
    body = {"qc": {"redos": {"Mara Quill of 12 High Street": "x"}}}
    assert "qc.redos.*: int_type" in api_answers.misfits(operation, body)


def test_a_route_may_send_a_response_of_its_own() -> None:
    router = APIRouter(route_class=api_answers.CheckedRoute)

    @router.get("/v1/studio/spend")
    async def spend() -> Response:
        return Response("later", status_code=202)

    @router.get("/")
    def index() -> dict[str, str]:
        return {"name": "x"}

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    assert client.get("/v1/studio/spend").status_code == 202
    with pytest.raises(api_answers.AnswerMisfit, match="status: missing"):
        client.get("/")


def test_only_a_slow_step_may_answer_that_it_was_started() -> None:
    started = {"production_id": "p1", "kind": "script", "running": True, "status": "started"}
    assert set(ANSWERS) > STARTED
    for operation in STARTED:
        assert api_answers.misfits(operation, started) == []
    assert api_answers.misfits("POST /v1/productions/{production_id}/review", started)

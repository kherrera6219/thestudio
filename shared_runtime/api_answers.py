"""Put ``api_models`` into the API descriptions, and compare real answers with them.

An answer is always served as it is. FastAPI's own ``response_model`` would drop a field that
the model does not know, and turn an old production with an odd record into a 500. Here an
answer that does not fit its description is noted in the log, without its values, and served.
In the tests it fails (``FAIL_ON_MISFIT``, set in ``conftest.py``).
"""

from __future__ import annotations

import functools
import inspect
import logging
import re
import time
from collections.abc import Callable, Mapping
from typing import Any, Final

from fastapi import Response
from fastapi.routing import APIRoute
from pydantic import TypeAdapter, ValidationError

from .api_models import ALSO, ANSWERS, FILES, STARTED, ErrorAnswer, StepStarted

LOGGER = logging.getLogger(__name__)
FAIL_ON_MISFIT = False
# The same misfit comes back with every reload of a page: once in this time is enough.
QUIET_SECONDS: Final = 600.0
# After a check, that operation is not checked again for this many times as long as it took. So
# the longest film costs a check now and then and not on each reload; small answers, always.
REST: Final = 20.0
_SHOWN: Final = 5
_NAME: Final = re.compile(r"[a-z][a-z0-9_]{0,40}")
_REFS: Final = "#/components/schemas/{model}"

_noted: dict[str, float] = {}
_rests_until: dict[str, float] = {}


class AnswerMisfit(AssertionError):
    """Only in tests: an answer is not what its description says."""


@functools.cache
def _checker(operation: str) -> TypeAdapter[Any]:
    return TypeAdapter(ANSWERS[operation])


@functools.cache
def _started_checker() -> TypeAdapter[Any]:
    return TypeAdapter(StepStarted)


def _was_started(operation: str, answer: Any) -> bool:
    return operation in STARTED and isinstance(answer, dict) and answer.get("status") == "started"


def misfits(operation: str, answer: Any) -> list[str]:
    """Where an answer differs from its description: field and reason, never a value."""
    try:
        checker = _started_checker() if _was_started(operation, answer) else _checker(operation)
        checker.validate_python(answer, strict=True)
    except ValidationError as exc:
        found = [
            f"{'.'.join(_part(p) for p in error['loc']) or 'the answer'}: {error['type']}"
            for error in exc.errors(include_url=False, include_input=False, include_context=False)
        ]
        return list(dict.fromkeys(found))
    return []


def _part(part: int | str) -> str:
    """List positions, and keys that may be a person's words, are not worth telling apart."""
    if isinstance(part, int):
        return "[]"
    return part if _NAME.fullmatch(part) else "*"


def check(operation: str, answer: Any) -> None:
    """Note an answer that does not fit. It never raises outside the tests."""
    started = time.monotonic()
    if started < _rests_until.get(operation, 0.0) and not FAIL_ON_MISFIT:
        return
    try:
        found = misfits(operation, answer)
    except Exception:
        LOGGER.exception("the answer of %s could not be compared", operation)
        return
    finally:
        ended = time.monotonic()
        _rests_until[operation] = ended + REST * (ended - started)
    if not found:
        return
    if FAIL_ON_MISFIT:
        raise AnswerMisfit(f"{operation} does not answer as described: {'; '.join(found)}")
    now = time.monotonic()
    shown = "; ".join(found[:_SHOWN]) + (
        f"; and {len(found) - _SHOWN} more" * (len(found) > _SHOWN)
    )
    key = f"{operation} {shown}"
    if now - _noted.get(key, -QUIET_SECONDS) < QUIET_SECONDS:
        return
    if len(_noted) > 500:
        _noted.clear()
    _noted[key] = now
    LOGGER.warning("%s does not answer as described: %s", operation, shown)


def _checked(operation: str, endpoint: Callable[..., Any]) -> Callable[..., Any]:
    if inspect.iscoroutinefunction(endpoint):

        @functools.wraps(endpoint)
        async def answer_async(*args: Any, **kwargs: Any) -> Any:
            answer = await endpoint(*args, **kwargs)
            if not isinstance(answer, Response):
                check(operation, answer)
            return answer

        return answer_async

    @functools.wraps(endpoint)
    def answer_sync(*args: Any, **kwargs: Any) -> Any:
        answer = endpoint(*args, **kwargs)
        if not isinstance(answer, Response):
            check(operation, answer)
        return answer

    return answer_sync


class CheckedRoute(APIRoute):
    """``APIRouter(route_class=CheckedRoute)``: compare each answer with ``ANSWERS``."""

    def __init__(self, path: str, endpoint: Callable[..., Any], **options: Any) -> None:
        for method in options.get("methods") or ["GET"]:
            if (operation := f"{method.upper()} {path}") in ANSWERS:
                endpoint = _checked(operation, endpoint)
        super().__init__(path, endpoint, **options)


# ---------------------------------------------------------------------------
# The API descriptions
# ---------------------------------------------------------------------------


def describe(schema: dict[str, Any], name_of: Callable[[str], str | None] | None = None) -> None:
    """Write every answer and the error format into an OpenAPI description, in place.

    ``name_of`` gives the service's own operation for one of the gateway.
    """
    named = {op: (name_of(op) if name_of else op) for op in {**ANSWERS, **FILES}}
    models = {own: ANSWERS[op] for op, own in named.items() if own and op in ANSWERS}
    refs, parts = TypeAdapter.json_schemas(
        [
            (key, "validation", TypeAdapter(model))
            for key, model in {**models, **ALSO, "started": StepStarted, "": ErrorAnswer}.items()
        ],
        ref_template=_REFS,
    )
    schemas = schema.setdefault("components", {}).setdefault("schemas", {})
    schemas.update(parts["$defs"])
    error = {
        "description": "Any error, in the one format of the API.",
        "content": {"application/json": {"schema": refs["", "validation"]}},
    }
    started = {own for op, own in named.items() if own and op in STARTED}
    files = {own: FILES[op] for op, own in named.items() if own and op in FILES}
    for path, methods in schema["paths"].items():
        for method, operation in methods.items():
            key = f"{method.upper()} {path}"
            responses = operation["responses"]
            if key in models:
                done = next(status for status in responses if status.startswith("2"))
                content = {"application/json": {"schema": refs[key, "validation"]}}
                responses[done]["content"] = content
            if key in started:
                responses["202"] = {
                    "description": "Started; it was not waited for (`Prefer: respond-async`).",
                    "content": {"application/json": {"schema": refs["started", "validation"]}},
                }
            for number, media in files.get(key, {}).items():
                responses[str(number)] = {
                    "description": "Part of the file." if number == 206 else "The file.",
                    "content": {media: {"schema": _file(media)}},
                }
            for status in ("401", "403", "422"):
                if status in responses:
                    responses[status]["content"] = error["content"]
            responses["default"] = error
    for unused in ("HTTPValidationError", "ValidationError"):
        schemas.pop(unused, None)


def _file(media: str) -> Mapping[str, Any]:
    text = media.startswith("text/") or media.endswith("ndjson")
    return {"type": "string"} if text else {"type": "string", "format": "binary"}

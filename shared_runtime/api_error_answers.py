"""Error answers of a FastAPI service in the one format of ``api_errors``."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import api_errors

_NO_BODY = frozenset({204, 304})


class ApiProblem(HTTPException):
    """An ``HTTPException`` that names its code. ``detail`` is what callers got before."""

    def __init__(
        self,
        status_code: int,
        detail: Any,
        *,
        code: str,
        message: str | None = None,
        next_step: str | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(
            status_code=status_code, detail=detail, headers=dict(headers) if headers else None
        )
        self.code = code
        self.message = message
        self.next_step = next_step


def answer(
    request: Request,
    status_code: int,
    detail: Any,
    *,
    code: str | None = None,
    message: str | None = None,
    next_step: str | None = None,
    headers: Mapping[str, str] | None = None,
) -> Response:
    """One error answer. Without a code it gets the general one of its status."""
    body = api_errors.error_body(
        jsonable_encoder(detail),
        code=code or api_errors.code_for_status(status_code),
        message=message,
        next_step=next_step,
        request_id=api_errors.request_id_of(request.scope),
    )
    return Response(
        api_errors.to_bytes(body),
        status_code=status_code,
        media_type="application/json",
        headers=dict(headers or {}),
    )


async def http_error(request: Request, exc: Exception) -> Response:
    """Every refusal that a route raises, and the router's own 404 and 405."""
    if not isinstance(exc, StarletteHTTPException):
        raise exc
    if exc.status_code in _NO_BODY:
        return Response(status_code=exc.status_code, headers=exc.headers)
    if isinstance(exc, ApiProblem):
        code, message, next_step = exc.code, exc.message, exc.next_step
    else:
        code, message, next_step = api_errors.code_of(exc.status_code, exc.__cause__), None, None
        if exc.status_code == 404 and request.scope.get("route") is None:
            code = "route_not_found"
    return answer(
        request,
        exc.status_code,
        exc.detail,
        code=code,
        message=message,
        next_step=next_step,
        headers=exc.headers,
    )


async def invalid_request(request: Request, exc: Exception) -> Response:
    """A body, query or header that does not fit the route."""
    if not isinstance(exc, RequestValidationError):
        raise exc
    problems = exc.errors()
    if any(problem["type"] == "string_unicode" for problem in problems):
        return unstorable_text(request)
    return answer(request, 422, problems, code="invalid_request")


def unstorable_text(request: Request) -> Response:
    """The caller's text has half of a surrogate pair or a zero byte: their mistake."""
    return answer(request, 400, api_errors.UNSTORABLE_TEXT, code="text_not_storable")


async def unexpected(request: Request, _exc: Exception) -> Response:
    """A failure nobody foresaw. It is raised again after this answer, so the trace is logged."""
    request_id = api_errors.request_id_of(request.scope)
    # This answer passes no middleware, so it brings its own headers.
    headers = {"X-Correlation-Id": request_id, "X-Content-Type-Options": "nosniff"}
    headers["Cache-Control"] = "no-store"
    return answer(request, 500, api_errors.UNFORESEEN, headers=headers)


def install(app: FastAPI) -> None:
    """Answer every error of this service in the one format."""
    app.add_exception_handler(StarletteHTTPException, http_error)
    app.add_exception_handler(RequestValidationError, invalid_request)
    app.add_exception_handler(Exception, unexpected)

"""One format for every error answer, next to the ``detail`` that callers already read.

    {"detail": ..., "error": {"code": "...", "message": "...", "next_step": "...",
                              "request_id": "..."}}

``detail`` stays as it always was. ``code`` never changes its meaning, ``message`` and
``next_step`` are for a person, and ``request_id`` finds the request in the logs (it is also the
``X-Correlation-Id`` header). ``CODES`` below is the only list of codes; ``docs/ERROR_CODES.md``
is written from it by ``scripts/generate_error_codes.py``.

Where a code comes from, first match:

1. the route raised ``api_error_answers.ApiProblem`` with a code;
2. the error behind the answer (``raise HTTPException(...) from exc``) has an ``api_code``;
3. the HTTP status (``BY_STATUS``).

Standard library only, so that the ASGI middleware can use it too.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from shared_runtime.audit_identity import clean_request_id


@dataclass(frozen=True)
class ErrorCode:
    """What one code means and what a person can do about it."""

    status: int
    # Said when the error has no words of its own, or always when ``own_words`` is off.
    message: str
    next_step: str
    # Off where the text of the error is for developers.
    own_words: bool = True


_AGAIN = "Try again in a minute. If it keeps happening, make a diagnostic report under Settings."

CODES: Final[dict[str, ErrorCode]] = {
    # The request itself
    "bad_request": ErrorCode(
        400, "The request can't be used as it is.", "Correct what the message names and try again."
    ),
    "text_not_storable": ErrorCode(
        400,
        "The text has a character that can't be saved.",
        "Remove the character, often a broken emoji, and try again.",
    ),
    "invalid_request": ErrorCode(
        422, "A field is missing or not valid.", "Correct the fields that are named and try again."
    ),
    "request_too_large": ErrorCode(
        413, "This request is too large.", "Send less at once: shorten the text or split it."
    ),
    "range_past_the_end": ErrorCode(
        416,
        "The file ends before the part that was asked for.",
        "Ask for a part inside the size in the Content-Range header.",
    ),
    "route_not_found": ErrorCode(
        404,
        "The studio has no such address.",
        "Check the address. After an update, reload the console.",
        own_words=False,
    ),
    "method_not_allowed": ErrorCode(
        405,
        "This address can't be used in this way.",
        "Check the method (GET, POST or DELETE) in the API description.",
        own_words=False,
    ),
    # Who asks
    "key_missing": ErrorCode(
        401,
        "This needs a key, and the request had none.",
        "Unlock the console again, or send a key in the X-API-Key header.",
        own_words=False,
    ),
    "key_invalid": ErrorCode(
        401,
        "The key or sign-in is not one the studio knows.",
        "Check the key. If keys were just changed, restart the studio and unlock the console.",
        own_words=False,
    ),
    "sign_in_expired": ErrorCode(
        401, "Your sign-in has expired.", "Sign in again.", own_words=False
    ),
    "role_missing": ErrorCode(
        403,
        "This key may not do that.",
        "Use a key with the right role: read, mutate or admin.",
        own_words=False,
    ),
    "rate_limited": ErrorCode(
        429,
        "Too many requests in a short time.",
        "Wait until the number of seconds in the Retry-After header has passed, then try again.",
        own_words=False,
    ),
    # What it is about
    "not_found": ErrorCode(
        404, "That could not be found.", "Check the id, or go back to the list and open it again."
    ),
    "production_deleted": ErrorCode(
        410,
        "This production was deleted.",
        "Look in Productions, Trash: there it can be put back until its days are over.",
    ),
    "not_possible_now": ErrorCode(
        409,
        "That is not possible at this point.",
        "Do what the message names first, or reload the page to see where the production is.",
    ),
    "production_busy": ErrorCode(
        409,
        "The studio is already working on this.",
        "Wait until that work is done, or stop it first.",
    ),
    "stopped": ErrorCode(
        409, "It was stopped, as you asked.", "Start it again when you are ready."
    ),
    "brief_not_ready": ErrorCode(
        409, "The brief is not ready to lock.", "Settle the points that are listed, then lock it."
    ),
    "spend_cap_reached": ErrorCode(
        409,
        "This would pass a spending cap.",
        "Raise the cap that the message names, or make the film shorter.",
    ),
    "rights_blocked": ErrorCode(
        409,
        "Legal stopped this because of someone else's rights.",
        "Take the real person, character, brand or lyric out of the shot and try again.",
    ),
    "prompt_refused": ErrorCode(
        422,
        "The provider refused the prompt, and a reworded one too.",
        "Rewrite the shot yourself, or leave it out.",
    ),
    # The studio and what it depends on
    "unexpected": ErrorCode(
        500, "Something went wrong inside the studio.", _AGAIN, own_words=False
    ),
    "service_failed": ErrorCode(502, "A part of the studio did not do its work.", _AGAIN),
    "studio_unreachable": ErrorCode(
        502,
        "The studio's main service is not answering.",
        "Wait a minute while it starts. If it stays away, restart theStudio.",
        own_words=False,
    ),
    "internal_key_rejected": ErrorCode(
        502,
        "The studio's own services do not accept each other's key.",
        "Restart theStudio, so that all of it reads the same INTERNAL_SERVICE_API_KEY.",
        own_words=False,
    ),
    "provider_failed": ErrorCode(
        502,
        "The provider did not deliver.",
        "Try the step again. What was already made is kept.",
    ),
    "render_failed": ErrorCode(
        502, "The film could not be put together.", "Try the step again. The clips are kept."
    ),
    "service_unavailable": ErrorCode(503, "A part of the studio is not available now.", _AGAIN),
    "provider_not_set_up": ErrorCode(
        503,
        "No provider is set up for this.",
        "Add the provider's key under Settings, then try again.",
    ),
    "database_unavailable": ErrorCode(
        503,
        "The studio's database is not answering.",
        "Check whether your last change is there, then try again shortly.",
    ),
    "media_store_unavailable": ErrorCode(503, "The studio's media store is not answering.", _AGAIN),
    "render_worker_unavailable": ErrorCode(503, "The render worker is not answering.", _AGAIN),
    "shutting_down": ErrorCode(
        503, "The studio is shutting down.", "Start the step again when the studio is back."
    ),
    "not_ready": ErrorCode(
        503,
        "The studio is not ready yet.",
        "Wait a minute while its services start, then try again.",
        own_words=False,
    ),
    "live_updates_unavailable": ErrorCode(
        503,
        "Live updates are not available now.",
        "Reload the page to see the newest state. They come back by themselves.",
        own_words=False,
    ),
    "gateway_not_configured": ErrorCode(
        503,
        "The gateway's settings are not complete.",
        "Check INTERNAL_SERVICE_API_KEY and the sign-in settings, then restart theStudio.",
        own_words=False,
    ),
    "still_working": ErrorCode(
        504,
        "This step is taking longer than the console waits.",
        "Reload the page in a few minutes, before you start the step again.",
    ),
}

BY_STATUS: Final[dict[int, str]] = {
    400: "bad_request",
    401: "key_invalid",
    403: "role_missing",
    404: "not_found",
    405: "method_not_allowed",
    409: "not_possible_now",
    410: "production_deleted",
    413: "request_too_large",
    416: "range_past_the_end",
    422: "invalid_request",
    429: "rate_limited",
    500: "unexpected",
    502: "service_failed",
    503: "service_unavailable",
    504: "still_working",
}
MAX_FIELDS_NAMED = 4
UNFORESEEN: Final = "Internal Server Error"
UNSTORABLE_TEXT: Final = "The text has a character that can't be saved. Remove it and try again."


def code_for_status(status: int) -> str:
    """The general code of a status that no closer code was given for."""
    return BY_STATUS.get(status, "unexpected" if status >= 500 else "bad_request")


def code_of(status: int, cause: BaseException | None) -> str:
    """The ``api_code`` of the error behind an answer, else the general one of its status."""
    code = getattr(cause, "api_code", None)
    return str(code) if _fits(code, status) else code_for_status(status)


def _fits(code: Any, status: int) -> bool:
    return isinstance(code, str) and code in CODES and CODES[code].status == status


def error_body(
    detail: Any,
    *,
    code: str,
    request_id: str,
    message: str | None = None,
    next_step: str | None = None,
) -> dict[str, Any]:
    """The whole answer: today's ``detail`` as it is, and the ``error`` beside it."""
    known = CODES[code]
    said = message or (_said(detail) if known.own_words else "") or known.message
    return {
        "detail": detail,
        "error": {
            "code": code,
            "message": said,
            "next_step": next_step or known.next_step,
            "request_id": request_id,
        },
    }


def _said(detail: Any) -> str:
    """The words for a person in a ``detail``. What the caller sent is never repeated."""
    if isinstance(detail, str):
        text = detail.strip()
        return text[:1].upper() + text[1:]
    if isinstance(detail, Mapping):
        return _said(detail.get("message") or detail.get("user_message") or "")
    if isinstance(detail, list):
        named = [_field(item) for item in detail if isinstance(item, Mapping)]
        more = len(named) - MAX_FIELDS_NAMED
        shown = "; ".join(named[:MAX_FIELDS_NAMED])
        return f"{shown}; and {more} more" if more > 0 else shown
    return ""


def _field(problem: Mapping[str, Any]) -> str:
    """One problem that FastAPI found: ``title: Field required``."""
    where = [str(part) for part in problem.get("loc") or () if part not in {"body", "query"}]
    said = str(problem.get("msg") or "is not valid")
    return f"{'.'.join(where)}: {said}" if where else said


def request_id_of(scope: Any) -> str:
    """The id that the logs have for this request. Makes one when nobody has yet."""
    state = scope.setdefault("state", {})
    if not (found := state.get("correlation_id")):
        sent = {name.lower(): value for name, value in scope.get("headers") or ()}
        found = (
            clean_request_id(sent.get(b"x-request-id", b"").decode("latin-1"))
            or clean_request_id(sent.get(b"x-correlation-id", b"").decode("latin-1"))
            or uuid.uuid4().hex
        )
        state["correlation_id"] = found
    return str(found)


def passed_on(payload: Any, status: int) -> dict[str, str]:
    """The code, message and next step in another service's answer, when they fit ``status``."""
    error = payload.get("error") if isinstance(payload, Mapping) else None
    if not isinstance(error, Mapping) or not _fits(error.get("code"), status):
        return {}
    return {name: str(error[name]) for name in ("code", "message", "next_step") if error.get(name)}


def is_unforeseen(payload: Mapping[str, Any]) -> bool:
    """Whether another service's answer is its general "something went wrong"."""
    return payload.get("detail") == UNFORESEEN


def to_bytes(body: Mapping[str, Any]) -> bytes:
    """The body as compact JSON. Half of a surrogate pair is escaped, not a new error."""
    try:
        return json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
    except UnicodeEncodeError:
        return json.dumps(body, separators=(",", ":")).encode()


# ---------------------------------------------------------------------------
# The list for docs/ERROR_CODES.md
# ---------------------------------------------------------------------------


def codes_table() -> str:
    """Every code as a Markdown table, in the order of ``CODES``."""
    rows = ["| Code | HTTP | Message | Next step |", "|---|---|---|---|"]
    rows += [f"| `{c}` | {e.status} | {e.message} | {e.next_step} |" for c, e in CODES.items()]
    return "\n".join(rows)

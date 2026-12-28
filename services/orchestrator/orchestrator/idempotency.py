"""idempotency.py: a request that is sent twice is carried out, and paid for, once (V028).

A caller gives an action an ``Idempotency-Key`` and sends the same key when it tries the same
action again. For 24 hours:

- the same key with the same body gets the first answer (``Idempotency-Replayed: true``);
- the same key with another body is a mistake: 422;
- while the first request still runs, the second waits a few seconds, then gets 409 with
  ``Retry-After``.

What is kept: an answer that says it worked, and any answer after money may have been spent
(``Idempotency-Replayed: false`` says so). A refusal or a failure that cost nothing is
forgotten, so the same key can simply try again.

A process that dies holds its key for one lease (a minute), not for a day. If a paid call may
have gone out by then (``mark_spent``, in the transaction of the reservation), nothing is
carried out again by itself: the caller is told to look first. Otherwise the next request takes
over, and the old one, should it still live, can neither spend nor answer: ``token`` is the
fence. A new production and its key are saved in one transaction (``keep_answer``).

Keys are per caller: the key and the roles that the request came with.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable, MutableMapping
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Final

from . import auth
from .job_fence import Job, JobLost, lease_s
from .storage_core import get_connection

LOGGER = logging.getLogger(__name__)

KEEP_HOURS: Final[int] = 24
# A longer answer is not kept; a repeat is then told that it was done.
MAX_ANSWER_BYTES: Final[int] = 1024 * 1024
WAIT_S: Final[float] = 3.0
_LOOK_S: Final[float] = 0.2
_METHODS: Final[frozenset[str]] = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_KEY: Final[re.Pattern[str]] = re.compile(r"[\x21-\x7e]{1,200}")
_PRODUCTION: Final[re.Pattern[str]] = re.compile(r"/internal/productions/([A-Za-z0-9._-]{1,128})")
REPLAYED: Final[str] = "idempotency-replayed"

BAD_KEY = "The Idempotency-Key must be 1 to 200 plain characters without spaces."
OTHER_BODY = (
    "This Idempotency-Key was already used for a different request. Use a new key for a new action."
)
STILL_RUNNING = (
    "This was already asked for, and the studio is still working on it. Try again in a few seconds."
)
CUT_SHORT = (
    "This was cut short, and it may already have cost something, so it was not started again. "
    "Reload the page to see what is there before you start it again."
)
NOT_KEPT = (
    "This was already done. Its answer is not kept any more; reload the page to see the result."
)
DATABASE_AWAY = "The studio's database is not answering, so nothing was done. Try again shortly."


@dataclass(slots=True)
class Asked:
    """The request being carried out under a key."""

    request_id: str
    token: int
    # Set once its answer is stored: what goes on in the background is a job's business.
    answered: bool = False


@dataclass(frozen=True, slots=True)
class Found:
    """What there is under a key: a request to carry out, an answer, or neither yet."""

    asked: Asked | None = None
    http_status: int = 0
    answer: str | None = None
    other_body: bool = False


current: ContextVar[Asked | None] = ContextVar("studio_idempotency", default=None)


# ---------------------------------------------------------------------------
# The table
# ---------------------------------------------------------------------------

# What nobody waits for any more. A request that still runs is never too old. It holds nothing
# that comes from a request, so it may be put into a query as it is.
_TOO_OLD: Final[str] = f"""
    created_at < clock_timestamp() - INTERVAL '{KEEP_HOURS} hours'
    AND (status = 'done' OR lease_until < clock_timestamp())
"""


def begin(
    request_id: str, *, operation: str, actor: str, production_id: str | None, fingerprint: str
) -> Found:
    """Take a key, or say what is known under it. ``Found()``: it runs right now."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"DELETE FROM studio_idempotency WHERE request_id = %s AND {_TOO_OLD}",  # nosec B608
            (request_id,),
        )
        cur.execute(
            """
            INSERT INTO studio_idempotency
                (request_id, operation, actor, production_id, fingerprint, lease_until)
            VALUES (%s, %s, %s, %s, %s, clock_timestamp() + make_interval(secs => %s))
            ON CONFLICT (request_id) DO NOTHING RETURNING token
            """,
            (request_id, operation, actor, production_id, fingerprint, lease_s()),
        )
        if row := cur.fetchone():
            return Found(Asked(request_id, int(row[0])))
        cur.execute(
            """
            SELECT fingerprint, status, http_status, answer, spent,
                   lease_until > clock_timestamp()
            FROM studio_idempotency WHERE request_id = %s FOR UPDATE
            """,
            (request_id,),
        )
        row = cur.fetchone()
        if row is None:  # it was given back just now
            return Found()
        known, status, http_status, answer, spent, alive = row
        if known != fingerprint:
            return Found(other_body=True)
        if status == "done":
            return Found(http_status=int(http_status), answer=answer)
        if alive:
            return Found()
        if spent:
            refusal = json.dumps({"detail": CUT_SHORT})
            _store(cur, request_id, 409, refusal)
            return Found(http_status=409, answer=refusal)
        cur.execute(
            """
            UPDATE studio_idempotency
            SET token = DEFAULT, lease_until = clock_timestamp() + make_interval(secs => %s)
            WHERE request_id = %s RETURNING token
            """,
            (lease_s(), request_id),
        )
        return Found(Asked(request_id, int(cur.fetchone()[0])))


def _store(cur: Any, request_id: str, http_status: int, answer: str | None) -> None:
    cur.execute(
        "UPDATE studio_idempotency SET status = 'done', lease_until = NULL, "
        "http_status = %s, answer = %s WHERE request_id = %s",
        (http_status, answer, request_id),
    )


def _short_enough(answer: str) -> str | None:
    text = answer.replace("\x00", "")
    return text if len(text.encode("utf-8", "replace")) <= MAX_ANSWER_BYTES else None


def renew(asked: Asked) -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE studio_idempotency
            SET lease_until = clock_timestamp() + make_interval(secs => %s)
            WHERE request_id = %s AND token = %s AND status = 'running'
            """,
            (lease_s(), asked.request_id, asked.token),
        )


def _hold(cur: Any, asked: Asked) -> None:
    """Lock the key's row; raise when a later attempt took the request over."""
    cur.execute(
        "SELECT 1 FROM studio_idempotency WHERE request_id = %s AND token = %s FOR UPDATE",
        (asked.request_id, asked.token),
    )
    if cur.fetchone() is None:
        raise JobLost("a later attempt at this request took over, so this one starts nothing new")


def mark_spent(cur: Any, job: Job | None) -> None:
    """In the transaction of a reservation: from here on this request may have cost money.

    A job has its own fence, and goes on when its request has long been answered.
    """
    asked = current.get()
    if asked is None or asked.answered:
        return
    if job is None:
        _hold(cur, asked)
    cur.execute(
        "UPDATE studio_idempotency SET spent = TRUE WHERE request_id = %s AND token = %s",
        (asked.request_id, asked.token),
    )


def keep_answer(cur: Any, http_status: int, answer: dict[str, Any], production_id: str) -> None:
    """Store the answer about a new production in the transaction that makes it, so there is
    never one of them without the other."""
    asked = current.get()
    if asked is None:
        return
    _hold(cur, asked)
    _store(cur, asked.request_id, http_status, _short_enough(json.dumps(answer, default=str)))
    cur.execute(
        "UPDATE studio_idempotency SET production_id = %s WHERE request_id = %s",
        (production_id, asked.request_id),
    )


def end(asked: Asked, http_status: int, answer: str) -> bool:
    """The request has its answer. Whether that was kept, or the key given back."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT status, spent FROM studio_idempotency "
            "WHERE request_id = %s AND token = %s FOR UPDATE",
            (asked.request_id, asked.token),
        )
        row = cur.fetchone()
        if row is None:
            return False
        worked = 200 <= http_status < 300
        if not worked and row[0] == "done":  # the work was saved, only its answer went wrong
            return True
        if worked or row[1]:
            _store(cur, asked.request_id, http_status, _short_enough(answer))
            return True
        cur.execute("DELETE FROM studio_idempotency WHERE request_id = %s", (asked.request_id,))
        return False


def forget_production(cur: Any, production_id: str) -> None:
    """A production is deleted for good: so are the answers about it."""
    cur.execute(
        "UPDATE studio_idempotency SET answer = NULL WHERE production_id = %s", (production_id,)
    )


def purge(_settings: Any) -> int:
    """Remove the keys that are too old to count. Returns how many."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(f"DELETE FROM studio_idempotency WHERE {_TOO_OLD}")  # nosec B608
        return int(cur.rowcount)


# ---------------------------------------------------------------------------
# The requests
# ---------------------------------------------------------------------------

Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]


def fingerprint(query: bytes, body: bytes) -> str:
    """What was asked. The provider keys (``vault``) stay out: they are not part of it, and a
    person may have corrected one before trying again."""
    try:
        given = json.loads(body) if body else {}
        if isinstance(given, dict):
            given.pop("vault", None)
        plain = json.dumps(given, sort_keys=True).encode()
    except ValueError, RecursionError:
        plain = body
    return hashlib.sha256(query + b"\n" + plain).hexdigest()


class IdempotencyMiddleware:
    """Pure ASGI. Add it first of all middleware, so that it runs last."""

    def __init__(self, app: Callable[..., Awaitable[None]], *, settings: Callable[[], Any]) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: MutableMapping[str, Any], receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in _METHODS:
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
        key = headers.get("idempotency-key", "").strip()
        # Without a key that opens something, the route itself refuses the request.
        who = auth.who_asks(self.settings(), headers) if key else None
        if who is None:
            await self.app(scope, receive, send)
            return
        if not _KEY.fullmatch(key):
            await _say(send, 400, BAD_KEY)
            return
        body = await _read(receive)
        if body is None:
            return
        operation = f"{scope['method']} {scope['path']}"
        parts = [who.actor.label, ",".join(sorted(who.roles)), operation, key]
        try:
            found = await self._find(
                hashlib.sha256("\n".join(parts).encode()).hexdigest(),
                operation=operation[:500],
                actor=who.actor.label,
                production_id=_production(scope["path"]),
                fingerprint=fingerprint(scope.get("query_string") or b"", body),
            )
        except Exception:  # nothing is known, so nothing is done
            LOGGER.warning(
                "a key could not be looked up, so its request was refused", exc_info=True
            )
            await _say(send, 503, DATABASE_AWAY, {"retry-after": "5"})
            return
        if found.asked is not None:
            await self._carry_out(found.asked, scope, _again(body, receive), send)
        elif found.other_body:
            await _say(send, 422, OTHER_BODY)
        elif not found.http_status:
            await _say(send, 409, STILL_RUNNING, {"retry-after": "3"})
        elif found.answer is None:
            await _say(send, 409, NOT_KEPT, {REPLAYED: "true"})
        else:
            await _send(send, found.http_status, found.answer.encode(), {REPLAYED: "true"})

    async def _find(self, request_id: str, **given: Any) -> Found:
        """Take the key, or wait a little for the answer of who has it."""
        until = time.monotonic() + WAIT_S
        while True:
            found = await asyncio.to_thread(begin, request_id, **given)
            settled = found.asked or found.http_status or found.other_body
            if settled or time.monotonic() >= until:
                return found
            await asyncio.sleep(_LOOK_S)

    async def _carry_out(
        self, asked: Asked, scope: MutableMapping[str, Any], receive: Receive, send: Send
    ) -> None:
        answer: list[Message] = []

        async def hold_back(message: Message) -> None:
            answer.append(message)

        token = current.set(asked)
        beat = asyncio.create_task(_keep(asked))
        try:
            await self.app(scope, receive, hold_back)
        except BaseException:
            # It broke off. If it may have cost money, whoever asks again is told to look first.
            await _end(asked, 409, json.dumps({"detail": CUT_SHORT}))
            raise
        finally:
            beat.cancel()
            current.reset(token)
        if not answer:
            await _end(asked, 409, json.dumps({"detail": CUT_SHORT}))
            return
        start = answer[0]
        body = b"".join(m.get("body") or b"" for m in answer[1:])
        if await _end(asked, int(start["status"]), body.decode("utf-8", "replace")):
            start["headers"] = [*(start.get("headers") or ()), (REPLAYED.encode(), b"false")]
        for message in answer:
            await send(message)


async def _end(asked: Asked, http_status: int, answer: str) -> bool:
    """Never fails: without a record the lease runs out, and a repeat is decided then."""
    try:
        kept = await asyncio.shield(asyncio.to_thread(end, asked, http_status, answer))
    except Exception:
        LOGGER.warning("the answer under a key could not be stored", exc_info=True)
        return False
    asked.answered = True
    return kept


async def _keep(asked: Asked) -> None:
    while True:
        await asyncio.sleep(lease_s() / 3)
        with contextlib.suppress(Exception):  # the database is away; the next beat may work
            await asyncio.to_thread(renew, asked)


def _production(path: str) -> str | None:
    found = _PRODUCTION.match(path)
    return found.group(1) if found else None


async def _read(receive: Receive) -> bytes | None:
    """The whole body (its size is limited further out), or None when the caller went away."""
    parts: list[bytes] = []
    while True:
        message = await receive()
        if message["type"] != "http.request":
            return None
        parts.append(message.get("body") or b"")
        if not message.get("more_body"):
            return b"".join(parts)


def _again(body: bytes, receive: Receive) -> Receive:
    given = False

    async def from_start() -> Message:
        nonlocal given
        if given:
            return await receive()
        given = True
        return {"type": "http.request", "body": body, "more_body": False}

    return from_start


async def _say(send: Send, status: int, detail: str, headers: dict[str, str] | None = None) -> None:
    await _send(send, status, json.dumps({"detail": detail}).encode(), headers or {})


async def _send(send: Send, status: int, body: bytes, headers: dict[str, str]) -> None:
    given = {"content-type": "application/json", "content-length": str(len(body)), **headers}
    raw = [(name.encode(), value.encode()) for name, value in given.items()]
    await send({"type": "http.response.start", "status": status, "headers": raw})
    await send({"type": "http.response.body", "body": body})

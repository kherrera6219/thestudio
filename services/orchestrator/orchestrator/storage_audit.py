"""storage_audit.py: the activity log (V025). Who decided what, in entries that only grow.

``append`` runs inside the transaction of the decision it records: if the entry cannot be
written, the decision does not happen. Call it last, after every other lock: an advisory lock
puts the entries in one line and is held until the transaction ends. For work outside the
database (keys, files) write an entry before it starts and one for how it ended.

What the chain and its seal show, and what they cannot (``shared_runtime/audit_chain.py``):

- a changed, removed or moved entry, and entries cut off the end, even by someone who may
  write to the database, as long as they do not have the seal's secret;
- not someone who has that secret too, nor someone who puts back the whole table together
  with the seal it had at that moment. Each entry's log line names the number and hash of the
  entry before it, so the logs, and any export or backup kept elsewhere, show that.

A changed secret, or a seal that does not match, never stops the studio: the next entry is
``seal_renewed``, which says why, and stays in the log.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterator, Mapping
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any, Final

from shared_runtime import audit_chain, config
from shared_runtime.audit_identity import SYSTEM, Actor
from shared_runtime.logging_config import audit_log

from .settings import Settings
from .storage_core import get_connection

_LOCK_KEY: Final[int] = 0x57D10_A0D17  # "studio audit"
# The first one set is used. All are made by the installer; none is stored in the database.
SEAL_SECRETS: Final[tuple[str, ...]] = (
    "APPROVAL_HMAC_SECRET",
    "INTERNAL_SERVICE_API_KEY",
    "ORCHESTRATOR_ADMIN_API_KEY",
)
_NO_SECRET: Final[str] = "thestudio-has-no-secret"
_COLUMNS: Final[str] = "seq, at, actor, key_id, action, production_id, detail, prev_hash, hash"
_MAX_TEXT: Final[int] = 2000
CARRIED: Final[str] = "carried_over"
TABLES: Final[frozenset[str]] = frozenset({"studio_audit", "studio_audit_head"})

# Settings that change what the studio may spend, or on what. They come from the environment,
# so nobody "saves" them: the log notes them when the studio starts with other values.
SPEND_SETTINGS: Final[tuple[str, ...]] = (
    "STUDIO_MONTHLY_CAP_USD",
    "STUDIO_MEDIA_PROVIDER",
    "STUDIO_VIDEO_ROUTES",
    "STUDIO_COMPARE_TAKES",
    "STUDIO_RATES_JSON",
    "STUDIO_GEMINI_IMAGE_MODEL",
    "STUDIO_GEMINI_VIDEO_MODEL",
    "STUDIO_GEMINI_VOICE_MODEL",
    "STUDIO_GEMINI_MUSIC_MODEL",
    "STUDIO_XAI_VIDEO_MODEL",
    "LLM_PROVIDER",
    "GEMINI_MODEL",
    "OPENAI_MODEL",
    "ANTHROPIC_MODEL",
)

# Set by the key check (``auth.py``) for the request, and copied into the work it starts.
current_actor: ContextVar[Actor] = ContextVar("audit_actor", default=SYSTEM)
current_request_id: ContextVar[str] = ContextVar("audit_request_id", default="")


def acting_as() -> str:
    """The key behind the current request, for records that hold one text."""
    return current_actor.get().label


def _secret() -> str:
    for name in SEAL_SECRETS:
        value = config.text(name, default="")
        if value and not value.startswith("CHANGE_ME"):
            return value
    return _NO_SECRET


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------


def _clean(value: Any) -> Any:
    """A value that reads back from the database exactly as it was hashed."""
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value) or abs(value) > 1e12:
            return str(value)
        rounded = round(value, 6)
        return int(rounded) if rounded.is_integer() else rounded
    if isinstance(value, Mapping):
        return {_clean(str(key)): _clean(item) for key, item in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [_clean(item) for item in value]
    text = str(value).replace("\x00", "").encode("utf-8", "replace").decode("utf-8")
    return text[:_MAX_TEXT]


def _row(row: Any) -> dict[str, Any]:
    detail = json.loads(row[6]) if isinstance(row[6], str) else row[6]
    return {
        "seq": int(row[0]),
        "at": _iso(row[1]),
        "actor": row[2],
        "key_id": row[3],
        "action": row[4],
        "production_id": row[5],
        "detail": detail,
        "prev_hash": row[7],
        "hash": row[8],
    }


def _iso(at: datetime) -> str:
    return at.astimezone(UTC).isoformat(timespec="microseconds")


def _head(cur: Any) -> tuple[int, str, str, str] | None:
    cur.execute("SELECT seq, hash, seal_id, seal FROM studio_audit_head")
    row = cur.fetchone()
    return (int(row[0]), row[1], row[2], row[3]) if row else None


def _last(cur: Any) -> tuple[int, str]:
    cur.execute("SELECT seq, hash FROM studio_audit ORDER BY seq DESC LIMIT 1")
    row = cur.fetchone()
    return (int(row[0]), row[1]) if row else (0, audit_chain.GENESIS)


def _seal_problem(head: tuple[int, str, str, str] | None, secret: str) -> str:
    """Why the seal cannot be trusted; empty when it holds."""
    if head is None:
        return "missing"
    seq, newest, made_with, seal = head
    if made_with != audit_chain.seal_id(audit_chain.public_key(secret)):
        return "other secret"
    return "" if seal == audit_chain.head_seal(secret, seq, newest) else "does not match"


def append(
    cur: Any,
    action: str,
    *,
    production_id: str | None = None,
    detail: Mapping[str, Any] | None = None,
    actor: Actor | None = None,
) -> dict[str, Any]:
    """Add one entry inside the caller's transaction. Call it last. Never put keys in it."""
    content = dict(detail or {})
    if actor is None and (request_id := current_request_id.get()):
        content["request_id"] = request_id
    return _append(cur, [(action, production_id, content, actor or current_actor.get())])[-1]


def _append(
    cur: Any, new: list[tuple[str, str | None, dict[str, Any], Actor]]
) -> list[dict[str, Any]]:
    cur.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
    secret = _secret()
    head = _head(cur)
    last_seq, last_hash = _last(cur)
    problem = _seal_problem(head, secret)
    if head is not None and not problem:
        # From the sealed end, not from the newest row: if rows were cut off, the gap stays.
        seq, prev = max(head[0], last_seq), head[1]
    else:
        seq, prev = max(last_seq, head[0] if head else 0), last_hash
        if head is None and last_seq == 0:
            first = {"note": "decisions made before this are not in the log"}
            new = [("log_started", None, first, SYSTEM), *new]
        else:
            new = [("seal_renewed", None, {"reason": problem}, SYSTEM), *new]
    cur.execute("SELECT clock_timestamp()")
    at = cur.fetchone()[0]
    entries = []
    for action, production_id, detail, actor in new:
        seq += 1
        entry: dict[str, Any] = {
            "seq": seq,
            "at": _iso(at),
            "actor": actor.name,
            "key_id": actor.key_id,
            "action": action,
            "production_id": production_id,
            "detail": detail if action == CARRIED else _clean(detail),
            "prev_hash": prev,
        }
        prev = entry["hash"] = audit_chain.entry_hash(entry)
        entries.append(entry)
    cur.executemany(
        f"INSERT INTO studio_audit ({_COLUMNS}) "  # nosec B608
        "VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)",
        [
            (
                *(e[k] for k in ("seq", "at", "actor", "key_id", "action", "production_id")),
                json.dumps(e["detail"]),
                e["prev_hash"],
                e["hash"],
            )
            for e in entries
        ],
    )
    cur.execute(
        """
        INSERT INTO studio_audit_head (seq, hash, seal_id, seal) VALUES (%s, %s, %s, %s)
        ON CONFLICT (only_row) DO UPDATE SET seq = EXCLUDED.seq, hash = EXCLUDED.hash,
            seal_id = EXCLUDED.seal_id, seal = EXCLUDED.seal
        """,
        (
            seq,
            prev,
            audit_chain.seal_id(audit_chain.public_key(secret)),
            audit_chain.head_seal(secret, seq, prev),
        ),
    )
    # The one before is certain to be saved; this one is only when the transaction commits.
    _anchor(entries[0]["seq"] - 1, entries[0]["prev_hash"])
    return entries


def _anchor(seq: int, newest: str) -> None:
    if seq:
        audit_log("activity log", entry=seq, hash=newest)


def record(
    settings: Settings,
    action: str,
    *,
    production_id: str | None = None,
    detail: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """One entry in its own transaction: before or after work that is not in the database."""
    with get_connection() as conn, conn.cursor() as cur:
        return append(cur, action, production_id=production_id, detail=detail)


def note_spend_settings(settings: Settings) -> None:
    """At startup: an entry when the settings that decide on spending are not what they were."""
    now = {name: value for name in SPEND_SETTINGS if (value := config.text(name, default=""))}
    now = _clean(now)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
        cur.execute(
            "SELECT detail FROM studio_audit WHERE action = 'spend_settings' "
            "ORDER BY seq DESC LIMIT 1"
        )
        row = cur.fetchone()
        before = row[0].get("settings", {}) if row else {}
        if row is None or before != now:
            changed = sorted(k for k in {*before, *now} if before.get(k) != now.get(k))
            was = {name: before.get(name, "") for name in changed}
            detail = {"settings": now, **({"before": was} if row else {})}
            append(cur, "spend_settings", detail=detail, actor=SYSTEM)
        head = _head(cur)
    if head:
        _anchor(head[0], head[1])


# ---------------------------------------------------------------------------
# Reading and checking
# ---------------------------------------------------------------------------


def list_entries(
    settings: Settings,
    *,
    production_id: str | None = None,
    action: str | None = None,
    before: int | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Entries, newest first. ``next_before`` is where the next page starts, if there is one."""
    limit = max(1, min(int(limit), 200))
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"SELECT {_COLUMNS} FROM studio_audit "  # nosec B608
            "WHERE (%s::text IS NULL OR production_id = %s) AND (%s::text IS NULL OR action = %s) "
            "AND (%s::bigint IS NULL OR seq < %s) ORDER BY seq DESC LIMIT %s",
            (production_id, production_id, action, action, before, before, limit + 1),
        )
        rows = [_row(row) for row in cur.fetchall()]
    more = len(rows) > limit
    return {"entries": rows[:limit], "next_before": rows[limit - 1]["seq"] if more else None}


def _all(cur: Any) -> Iterator[dict[str, Any]]:
    seq = -1
    while True:
        cur.execute(
            f"SELECT {_COLUMNS} FROM studio_audit WHERE seq > %s "  # nosec B608
            "ORDER BY seq LIMIT 2000",
            (seq,),
        )
        rows = cur.fetchall()
        if not rows:
            return
        for row in rows:
            yield _row(row)
        seq = int(rows[-1][0])


_SEAL_PROBLEMS: Final[dict[str, str]] = {
    "missing": "the seal on the end of the log is missing",
    "other secret": "the seal was made with another secret, so entries cut off the end would "
    "not show",
    "does not match": "the seal does not fit the end of the log: it was changed outside the studio",
}
_RENEWED: Final[dict[str, str]] = {
    "missing": "the old one was missing",
    "other secret": "the studio's secret had changed",
    "does not match": "the old one did not fit the log",
}


def _check(cur: Any, keep: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Walk the whole log. Needs a transaction that sees one moment (``_snapshot``)."""
    secret = _secret()
    check = audit_chain.ChainCheck()
    notes: list[str] = []
    checked = 0
    for entry in _all(cur):
        checked += 1
        check.add(entry)
        if entry["action"] == "seal_renewed":
            reason = str(entry["detail"].get("reason"))
            why = _RENEWED.get(reason, "it could not be checked")
            text = f"the seal was renewed at entry {entry['seq']} because {why}"
            if reason == "other secret":
                notes.append(f"{text}; for older entries it no longer proves that none is missing")
            else:
                check.note(text)
        if keep is not None:
            keep.append(entry)
    head = _head(cur)
    if head is not None or checked:
        problem = _seal_problem(head, secret)
        if problem:
            check.note(_SEAL_PROBLEMS[problem])
        elif head is not None and head[0] > check.seq:
            check.note(f"entries {check.seq + 1} to {head[0]} were cut off the end")
        elif head is not None and (head[0], head[1]) != (check.seq, check.hash):
            check.note("the end of the log is not the one that was sealed")
    if secret == _NO_SECRET:
        notes.append("no secret is set, so the seal proves nothing: set APPROVAL_HMAC_SECRET")
    state = "empty" if not checked and not check.problems else "verified"
    return {
        "state": "not_verified" if check.problems else state,
        "entries": checked,
        "last_seq": check.seq,
        "last_hash": check.hash,
        "seal_id": audit_chain.seal_id(audit_chain.public_key(secret)),
        "problems": check.problems,
        "notes": notes[-5:],
        "checked_at": datetime.now(UTC).isoformat(),
    }


def _snapshot(cur: Any) -> None:
    cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")


def verify(settings: Settings) -> dict[str, Any]:
    """Whether every entry is still what was written, and none is missing."""
    with get_connection() as conn, conn.cursor() as cur:
        _snapshot(cur)
        found = _check(cur)
    if found["state"] == "verified":
        _anchor(found["last_seq"], found["last_hash"])
    return found


def verify_in(conn: Any) -> dict[str, Any]:
    """Like ``verify``, for the log in another database: a restore that is only a test."""
    with conn.transaction(), conn.cursor() as cur:
        _snapshot(cur)
        return _check(cur)


def export(settings: Settings) -> bytes:
    """The whole log as a signed file (``scripts/verify_audit_export.py`` checks it)."""
    with get_connection() as conn, conn.cursor() as cur:
        _snapshot(cur)
        entries = list(_all(cur))
    return audit_chain.export(_secret(), entries, exported_at=datetime.now(UTC).isoformat())


# ---------------------------------------------------------------------------
# Restoring a backup
# ---------------------------------------------------------------------------


def after_restore(cur: Any, backup: str, restored: list[dict[str, Any]] | None) -> None:
    """In a restore's transaction: the current log stays, and says what was restored.

    ``restored`` is the backup's own log (None: from before there was one). On the same PC it
    is the beginning of the current log and nothing is added. On another one, or after the
    database was lost, its entries are added to the current log one by one, each whole and
    with its own hash, so the history comes along and can still be checked.
    """
    detail: dict[str, Any] = {"backup": backup}
    carried: list[dict[str, Any]] = []
    if restored:
        check = audit_chain.check_chain(restored)
        cur.execute("SELECT hash, detail->'entry'->>'hash' FROM studio_audit")
        known = {value for row in cur.fetchall() for value in row if value}
        carried = [entry for entry in restored if entry["hash"] not in known]
        detail |= {"log_entries": len(restored), "log_last_hash": restored[-1]["hash"]}
        if check.problems:
            # Kept in the backup's folder, but not mixed with entries that hold.
            detail["log_problem"] = check.problems[0]
            carried = []
        detail["carried_over"] = len(carried)
    actor = current_actor.get()
    _append(
        cur,
        [
            *((CARRIED, entry["production_id"], {"entry": entry}, SYSTEM) for entry in carried),
            ("restored", None, detail, actor),
        ],
    )


def read_rows(cur: Any, table: str) -> list[dict[str, Any]]:
    """The entries in a table that has the log's columns."""
    cur.execute(f"SELECT {_COLUMNS} FROM {table} ORDER BY seq")  # nosec B608
    return [_row(row) for row in cur.fetchall()]

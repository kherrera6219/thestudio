"""The activity log: who approved each dollar and each film, and whether anyone touched it."""

from __future__ import annotations

import asyncio
import importlib
import json
import threading
from collections import Counter
from typing import Any

import httpx
import psycopg
import pytest
import test_api_contract as public
from test_api_contract import world  # noqa: F401
from test_studio_productions import GOOD_BRIEF, MIGRATION_DIR, _make, db, pg_dsn  # noqa: F401
from test_studio_shoot import storage  # noqa: F401

from shared_runtime import audit_chain
from shared_runtime.audit_identity import Actor, key_id

access = importlib.import_module("orchestrator.database_access")
log = importlib.import_module("orchestrator.storage_audit")
jobs = importlib.import_module("orchestrator.storage_jobs")
pr = importlib.import_module("orchestrator.studio.production_records")
render = importlib.import_module("orchestrator.studio_render")
sp = importlib.import_module("orchestrator.storage_productions")

SECRET = "kept outside the database"
KIM = Actor("extra key", "aaaaaaaaaaaa")


@pytest.fixture
def fresh(db, pg_dsn, monkeypatch):
    """An empty log, and a connection that may do anything to it, as an intruder's would."""
    monkeypatch.setenv("APPROVAL_HMAC_SECRET", SECRET)
    _empty(pg_dsn)
    with psycopg.connect(pg_dsn, autocommit=True) as conn:
        yield conn


def _empty(dsn: str) -> None:
    with psycopg.connect(dsn) as conn:
        conn.execute("DROP TABLE studio_audit, studio_audit_head")
        conn.execute((MIGRATION_DIR / "V025_studio_audit.sql").read_text("utf-8"))
        # New tables: the studio's limited account gets its rights again, as at a start.
        app = f"{conn.info.dbname}_app"
        if conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (app,)).fetchone():
            access._grant(conn.cursor(), app)


def _entries(production_id: str | None = None) -> list[dict[str, Any]]:
    """Oldest first."""
    return log.list_entries(None, production_id=production_id, limit=200)["entries"][::-1]


def _actions(production_id: str | None = None) -> list[str]:
    return [entry["action"] for entry in _entries(production_id)]


def _write(count: int) -> None:
    for number in range(count):
        log.record(None, "note_added", detail={"number": number})


def _as_owner(conn: Any, statement: str) -> None:
    """What someone with the owner's password can do: take the triggers away first."""
    conn.execute("ALTER TABLE studio_audit DISABLE TRIGGER ALL")
    conn.execute("ALTER TABLE studio_audit_head DISABLE TRIGGER ALL")
    conn.execute(statement)


# ---------------------------------------------------------------------------
# The chain and its seal
# ---------------------------------------------------------------------------


def test_the_log_follows_and_reads_back(fresh) -> None:
    assert log.verify(None)["state"] == "empty"
    odd = {
        "text": 'é "\\ \x00\ud800\n',
        "usd": 12.3456789,
        "whole": 3.0,
        "none": None,
        "big": 1e300,
    }
    log.record(None, "note_added", detail={**odd, "deep": [{"b": 1, "a": True}]})
    _write(3)
    found = log.verify(None)
    assert (found["state"], found["entries"], found["last_seq"]) == ("verified", 5, 5), found
    assert found["problems"] == found["notes"] == []
    first, second = _entries()[:2]
    assert (first["action"], first["prev_hash"]) == ("log_started", audit_chain.GENESIS)
    assert second["prev_hash"] == first["hash"] and second["detail"]["usd"] == 12.345679
    page = log.list_entries(None, limit=2)
    assert [e["seq"] for e in page["entries"]] == [5, 4] and page["next_before"] == 4
    last = log.list_entries(None, limit=3, before=4)
    assert [e["seq"] for e in last["entries"]] == [3, 2, 1] and last["next_before"] is None


@pytest.mark.parametrize(
    ("attack", "problem"),
    [
        ("UPDATE studio_audit SET detail = '{\"number\": 9}' WHERE seq = 3", "entry 3 was changed"),
        ("UPDATE studio_audit SET actor = 'someone else' WHERE seq = 2", "entry 2 was changed"),
        ("UPDATE studio_audit SET at = at + interval '1 s' WHERE seq = 5", "entry 5 was changed"),
        ("DELETE FROM studio_audit WHERE seq = 3", "entry 3 missing"),
        ("DELETE FROM studio_audit WHERE seq = 1", "entry 1 missing"),
        (
            "UPDATE studio_audit SET seq = CASE seq WHEN 3 THEN -4 ELSE -3 END WHERE seq IN (3, 4);"
            "UPDATE studio_audit SET seq = -seq WHERE seq < 0",
            "entry 3 does not follow",
        ),
        ("DELETE FROM studio_audit WHERE seq > 3", "entries 4 to 5 were cut off the end"),
        ("DELETE FROM studio_audit", "entries 1 to 5 were cut off the end"),
        ("DELETE FROM studio_audit_head", "the seal on the end of the log is missing"),
        (
            "DELETE FROM studio_audit WHERE seq = 5; UPDATE studio_audit_head SET seq = 4, hash = "
            "(SELECT hash FROM studio_audit WHERE seq = 4)",
            "the seal does not fit",
        ),
    ],
)
def test_every_change_shows_and_keeps_showing(fresh, attack, problem) -> None:
    _write(4)
    for statement in attack.split(";"):
        _as_owner(fresh, statement)
    found = log.verify(None)
    assert found["state"] == "not_verified" and problem in " | ".join(found["problems"]), found
    # The studio goes on, and its next entry does not cover it up.
    _write(1)
    assert log.verify(None)["state"] == "not_verified"


def test_a_rewritten_log_needs_the_secret(fresh) -> None:
    """Whoever may write to the database can compute every hash, but not the seal."""
    _write(3)
    rows = _entries()
    rows[2]["detail"] = {"number": "forged"}
    prev = audit_chain.GENESIS
    for row in rows:
        row["prev_hash"] = prev
        prev = row["hash"] = audit_chain.entry_hash(row)
        _as_owner(
            fresh,
            f"UPDATE studio_audit SET detail = '{json.dumps(row['detail'])}', "
            f"prev_hash = '{row['prev_hash']}', hash = '{row['hash']}' WHERE seq = {row['seq']}",
        )
    _as_owner(fresh, f"UPDATE studio_audit_head SET hash = '{prev}'")
    assert "does not fit" in log.verify(None)["problems"][0]


def test_the_database_refuses_changes(fresh) -> None:
    _write(1)
    # A restore works in this mode, which switches ordinary triggers off.
    for mode in ("origin", "replica"):
        fresh.execute(f"SET session_replication_role = '{mode}'")
        for statement in (
            "UPDATE studio_audit SET actor = 'x'",
            "DELETE FROM studio_audit",
            "TRUNCATE studio_audit",
            "DELETE FROM studio_audit_head",
            "TRUNCATE studio_audit_head",
            "UPDATE studio_audit_head SET seq = 1",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege, match="only grows"):
                fresh.execute(statement)
    assert log.verify(None)["state"] == "verified"


def test_entries_written_at_the_same_time_stand_in_one_line(fresh) -> None:
    threads = [threading.Thread(target=_write, args=(5,)) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    found = log.verify(None)
    assert (found["state"], found["entries"]) == ("verified", 31), found


def test_a_new_secret_is_noted_and_the_log_goes_on(fresh, monkeypatch) -> None:
    _write(1)
    monkeypatch.setenv("APPROVAL_HMAC_SECRET", "another one")
    assert log.verify(None)["state"] == "not_verified"
    _write(1)
    found = log.verify(None)
    assert found["state"] == "verified" and "secret had changed" in found["notes"][0]
    assert _actions()[-2:] == ["seal_renewed", "note_added"]
    # An installation that never set a secret of its own still has the service key.
    monkeypatch.setenv("APPROVAL_HMAC_SECRET", "CHANGE_ME_generate")
    monkeypatch.setenv("INTERNAL_SERVICE_API_KEY", "another one")
    assert log.verify(None)["notes"] == found["notes"]


def test_the_logs_name_the_end_of_the_chain(fresh, capsys) -> None:
    """Someone who has the secret as well would also have to change the logs."""
    import logging

    from shared_runtime import logging_config

    _write(1)
    logger = logging.getLogger("thestudio.audit")
    kept = logger.handlers[:], logger.level, logger.propagate
    logging_config._configure_audit("orchestrator", "plain")
    try:
        capsys.readouterr()
        _write(1)
        assert f"entry=2 hash={_entries()[1]['hash']}" in capsys.readouterr().out
        log.verify(None)
        assert f"entry=3 hash={_entries()[2]['hash']}" in capsys.readouterr().out
    finally:
        logger.handlers[:], logger.level, logger.propagate = kept


def test_an_export_can_be_checked_by_anyone(fresh) -> None:
    _write(3)
    content = log.export(None)
    seal = log.verify(None)["seal_id"]
    good = audit_chain.check_export(content, expected_seal=seal)
    assert good["problems"] == [] and len(good["entries"]) == 4 and SECRET.encode() not in content
    lines = content.splitlines(keepends=True)
    for tampered in (
        content.replace(b'"number":1', b'"number":7'),
        b"".join([*lines[:2], *lines[3:]]),
        b"".join([lines[0], lines[2], lines[1], *lines[3:]]),
        b"".join([*lines[:-2], lines[-1]]),
        content.replace(b'"entries":4', b'"entries":3'),
        content + b"\n",
        b"".join(lines[:-1]),
        b"",
        b"[]\n",
    ):
        assert tampered != content
        assert audit_chain.check_export(tampered)["problems"], tampered[:80]
    # Signed again by someone else: whole in itself, but not this studio's.
    forged = audit_chain.export("not the secret", good["entries"], exported_at="now")
    assert audit_chain.check_export(forged)["problems"] == []
    assert "it was sealed by" in audit_chain.check_export(forged, expected_seal=seal)["problems"][0]


# ---------------------------------------------------------------------------
# One entry for one decision, or no decision
# ---------------------------------------------------------------------------


def _wait_for_a_cap(conn: Any, pid: str) -> None:
    conn.execute(
        """UPDATE productions SET metadata_json = '{"cost_hold": {"estimate_usd": 12}}'
        WHERE production_id = %s""",
        (pid,),
    )


def _decisions(pid: str) -> dict[str, Any]:
    """Every decision that is a database change, as a call that would go through."""
    ask = {"status": "draft"}
    return {
        "lock": lambda: sp.lock_production_brief(None, pid, cost_estimate_usd=5, cost_cap_usd=9),
        "cap": lambda: sp.approve_estimate(None, pid, cost_cap_usd=20),
        "start": lambda: jobs.claim(None, pid, "pipeline", owner="test"),
        "stop": lambda: jobs.request_stop(None, pid),
        "reopen": lambda: sp.update_production(
            None, pid, **ask, decision=sp.Decision("brief_reopened", "brief_locked", {})
        ),
    }


def test_without_its_entry_a_decision_does_not_happen(fresh, db, monkeypatch) -> None:
    pid = _make(db)["production_id"]
    act = _decisions(pid)
    append = log.append

    def refused(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("the log cannot be written")

    def state() -> tuple[Any, ...]:
        rows = fresh.execute(
            "SELECT row_to_json(p)::jsonb - 'updated_at' FROM productions p WHERE production_id = "
            "%s UNION ALL SELECT row_to_json(j)::jsonb FROM studio_jobs j WHERE production_id = %s",
            (pid, pid),
        )
        return tuple(json.dumps(row[0], sort_keys=True) for row in rows.fetchall())

    for name, action in (
        ("lock", "brief_locked"),
        ("cap", "cap_approved"),
        ("reopen", "brief_reopened"),
        ("lock", "brief_locked"),
        ("start", "work_started"),
        ("stop", "work_stopped"),
    ):
        if name == "cap":
            _wait_for_a_cap(fresh, pid)
        before, count = state(), len(_entries())
        monkeypatch.setattr(log, "append", refused)
        with pytest.raises(RuntimeError, match="cannot be written"):
            act[name]()
        assert state() == before, name
        monkeypatch.setattr(log, "append", append)
        act[name]()
        assert state() != before, name
        assert _actions(pid)[-1] == action and len(_entries()) == count + (2 if not count else 1)
    act["stop"]()  # asked again: no second entry
    assert _actions(pid).count("work_stopped") == 1


def test_only_a_review_can_deliver(fresh, db) -> None:
    pid = _make(db)["production_id"]
    fresh.execute("UPDATE productions SET status = 'in_review' WHERE production_id = %s", (pid,))
    approval = {"reviews": [{"decision": "approve", "reviewer": "made up"}]}
    with pytest.raises(pr.ProductionError):
        sp.update_production(None, pid, status="delivered", metadata=approval)
    assert sp.get_production(None, pid)["status"] == "in_review"
    late = sp.Decision("changes_requested", "in_production", {})
    with pytest.raises(pr.ProductionError, match="is in_review by now"):
        sp.update_production(None, pid, status="in_production", decision=late)
    assert _actions(pid) == []


def test_startup_notes_changed_spending_settings_once(fresh, monkeypatch) -> None:
    for name in log.SPEND_SETTINGS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("STUDIO_MONTHLY_CAP_USD", "50")
    for _start in range(2):
        log.note_spend_settings(None)
    assert _actions() == ["log_started", "spend_settings"]
    monkeypatch.setenv("STUDIO_MONTHLY_CAP_USD", "500")
    log.note_spend_settings(None)
    last = _entries()[-1]
    assert last["actor"] == "the studio" and last["detail"] == {
        "settings": {"STUDIO_MONTHLY_CAP_USD": "500"},
        "before": {"STUDIO_MONTHLY_CAP_USD": "50"},
    }


# ---------------------------------------------------------------------------
# From the browser's request to the entry
# ---------------------------------------------------------------------------


def _through_the_gateway(ask: Any) -> Any:
    async def run() -> Any:
        transport = httpx.ASGITransport(public.gateway.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gateway") as client:
            return await ask(client)

    return asyncio.run(run())


def test_one_film_leaves_one_entry_per_decision(world, pg_dsn) -> None:
    """Everything a person can decide, through the real gateway and orchestrator."""
    _empty(pg_dsn)

    async def film(client: httpx.AsyncClient) -> str:
        api = public._Api(client, world.studio, world.redis)
        pid = await public._from_idea_to_master(api)
        await public._a_feature(api, world.storage)
        await public._maintenance(api)
        return pid

    pid = _through_the_gateway(film)
    entries = _entries(pid)
    assert [entry["action"] for entry in entries] == [
        "rights_overridden",
        "brief_locked",
        *["work_started"] * 3,
        "cap_approved",
        *["work_started"] * 5,  # the script and the storyboard
        *["film_note"] * 2,
        "clip_choice",
        *["work_started"] * 2,  # the filming
        *["work_stopped"] * 2,  # after the work under way, and then at once
        "work_started",
        "changes_requested",
        "note_added",
        "changes_agreed",
        "film_approved",
        "cleanup_started",
        "cleanup_finished",
    ]
    approved = next(entry for entry in entries if entry["action"] == "film_approved")
    masters = approved["detail"]["masters"]
    assert masters and all(masters.values())  # which files were approved, by their digest
    assert _actions()[len(entries) + 1 :] == [
        "brief_locked",
        "act_approved",
        "act_changes_requested",
        "media_cleanup_set",
        "backup_started",
        "backup_finished",
        "restore_test_started",
        "restore_test_finished",
        "restore_started",
        "restored",
        "work_started",
        "restore_started",
        "restore_failed",
    ]
    assert log.verify(None)["state"] == "verified"
    # The film claims three of its runs itself; they keep the number of the request before.
    assert all(e["detail"]["request_id"] for e in entries)
    asked_by = Counter((e["actor"], e["key_id"]) for e in entries)
    person = ("admin key", key_id(public.ADMIN))
    assert asked_by == {person: len(entries) - 3, ("the studio", ""): 3}


def test_the_entry_names_the_key_and_not_the_name_it_was_given(world, pg_dsn) -> None:
    _empty(pg_dsn)
    made_up = {
        "x-studio-actor": "admin key",
        "x-studio-key-id": "bbbbbbbbbbbb",
        "x-request-id": "seen-in-both-logs",
    }

    async def ask(client: httpx.AsyncClient) -> tuple[str, dict[str, Any]]:
        async def post(path: str, body: dict[str, Any], key: str = public.MUTATE) -> dict[str, Any]:
            headers = {"x-api-key": key, **made_up}
            answer = await client.post(f"/v1/{path}", json=body, headers=headers)
            assert answer.status_code < 300, answer.text
            return dict(answer.json())

        made = await post("productions", {"title": "Boat", "brief": GOOD_BRIEF, "created_by": "Al"})
        pid = made["production_id"]
        await post(f"productions/{pid}/rights-review", {})
        body = {"cost_cap_usd": 60, "locked_by": "The Boss"}
        locked = await post(f"productions/{pid}/lock-brief", body)
        change = {"slot_id": "xai-api-key", "provider": "xai", "change": "add"}
        for stage in ("started", "finished"):
            await post("audit/key-changes", {**change, "stage": stage}, key="internal-key")
        return pid, locked

    pid, locked = _through_the_gateway(ask)
    mine = f"extra key {key_id(public.MUTATE)}"
    assert locked["metadata"]["brief_locked_by"] == mine and locked["created_by"] == mine
    entry = _entries(pid)[-1]
    assert entry["action"] == "brief_locked" and entry["detail"]["cap_usd"] == 60
    assert f"{entry['actor']} {entry['key_id']}" == mine
    assert entry["detail"]["request_id"] == "seen-in-both-logs"
    assert "Boss" not in json.dumps(_entries())
    started, finished = _entries()[-2:]
    assert (started["action"], finished["action"]) == ("key_change_started", "key_change_finished")
    assert started["actor"] == "console key" and started["detail"]["slot"] == "XAI-API-KEY"


def test_only_the_gateway_may_name_the_caller(world, pg_dsn) -> None:
    """The orchestrator takes a name only next to the internal service key."""
    settings = public.orchestrator.app.state.settings
    named = Actor("admin key", "bbbbbbbbbbbb")
    auth = public.orchestrator_auth
    assert auth._actor(settings, "internal-key", named) == named
    assert auth._actor(settings, "internal-key", None).name == "console key"
    other = auth._actor(settings, settings.admin_api_key or "another", named)
    assert other.key_id == key_id(settings.admin_api_key or "another")

"""A request that is sent twice is carried out, and paid for, once (``idempotency.py``)."""

from __future__ import annotations

import asyncio
import dataclasses
import importlib
import json
import uuid
from typing import Any

import httpx
import pytest
from test_live_job_recovery import database, live  # noqa: F401
from test_studio_productions import GOOD_BRIEF, client, db, pg_dsn  # noqa: F401

fence = importlib.import_module("orchestrator.job_fence")
repeats = importlib.import_module("orchestrator.idempotency")
llm = importlib.import_module("orchestrator.llm_delegation")
main = importlib.import_module("orchestrator.main")
sp = importlib.import_module("orchestrator.storage_productions")
spend = importlib.import_module("orchestrator.storage_spend")

NEW = "/internal/productions"


def _key() -> dict[str, str]:
    return {"Idempotency-Key": uuid.uuid4().hex, "x-api-key": "mine"}


def _one(sql: str, *params: Any) -> Any:
    with sp.get_connection() as conn:
        return conn.execute(sql, params).fetchone()[0]


def _expire(where: str = "TRUE") -> None:
    """The process that took the key has been gone for a while."""
    with sp.get_connection() as conn:
        conn.execute(
            f"UPDATE studio_idempotency SET lease_until = NOW() - INTERVAL '1 s' WHERE {where}"
        )


@pytest.fixture(autouse=True)
def _quick(monkeypatch):
    monkeypatch.setattr(repeats, "WAIT_S", 0.3)
    mine = dataclasses.replace(main.SETTINGS, admin_api_key="mine", internal_service_api_key="hers")
    monkeypatch.setattr(main, "SETTINGS", mine)


@pytest.fixture
def model(monkeypatch):
    """A model that is paid for. Counts its calls; a test can hold it back."""

    class Model:
        calls = 0
        go_on: Any = None
        reached: Any = None

        async def answer(self, **_kwargs):
            self.calls += 1
            if self.go_on is not None:
                self.reached.set()
                await self.go_on.wait()
            updates = {"logline": f"idea {self.calls}"}
            return {"reply": "Lovely.", "brief_updates": updates}, "gemini", "m", "r"

    fake = Model()
    monkeypatch.setattr(llm, "_call_with_agent_system", fake.answer)
    return fake


def test_a_production_is_made_once(client, db) -> None:
    key = _key()
    first = client.post(NEW, json={"title": "Once", "brief": GOOD_BRIEF}, headers=key)
    assert first.status_code == 201 and first.headers["idempotency-replayed"] == "false"
    # The order of the fields does not make it another request.
    again = client.post(NEW, json={"brief": GOOD_BRIEF, "title": "Once"}, headers=key)
    assert again.status_code == 201 and again.headers["idempotency-replayed"] == "true"
    assert again.json() == first.json()
    other = client.post(NEW, json={"title": "Another"}, headers=key)
    assert other.status_code == 422 and "different request" in other.json()["detail"]
    assert _one("SELECT COUNT(*) FROM productions") == 1
    # A new action, the same key on another route, and no key at all are requests of their own.
    pid = first.json()["production_id"]
    assert client.post(NEW, json={"title": "Once"}, headers=_key()).status_code == 201
    hers = client.post(NEW, json={"title": "Hers"}, headers={**key, "x-api-key": "hers"})
    assert hers.status_code == 201 and hers.json()["title"] == "Hers"
    assert client.post(f"{NEW}/{pid}/trash", headers=key).status_code == 200
    for _ in range(2):
        plain = client.post(NEW, json={"title": "Once"})
        assert plain.status_code == 201 and "idempotency-replayed" not in plain.headers
    assert _one("SELECT COUNT(*) FROM productions") == 5


def test_ten_at_once_make_one_production(db, client, monkeypatch) -> None:
    monkeypatch.setattr(repeats, "WAIT_S", 5)
    key = _key()

    async def press() -> list[httpx.Response]:
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as api:
            return await asyncio.gather(
                *(api.post(NEW, json={"title": "Once"}, headers=key) for _ in range(10))
            )

    answers = asyncio.run(press())
    assert {a.status_code for a in answers} == {201}
    assert len({a.json()["production_id"] for a in answers}) == 1
    assert _one("SELECT COUNT(*) FROM productions") == 1


def test_the_answer_is_saved_with_the_production(client, db, monkeypatch) -> None:
    """The process dies right after the production is saved: a repeat finds it."""
    key = _key()

    def away(*_args: Any) -> bool:
        raise RuntimeError("gone")

    with monkeypatch.context() as patch:
        patch.setattr(repeats, "end", away)
        made = client.post(NEW, json={"title": "Once"}, headers=key).json()
    _expire()
    again = client.post(NEW, json={"title": "Once"}, headers=key)
    assert again.headers["idempotency-replayed"] == "true"
    assert again.json() == {**made, "created_at": again.json()["created_at"]}

    # And one that cannot be saved with its answer is not made at all.
    def full(*_args: Any) -> None:
        raise RuntimeError("the disk is full")

    monkeypatch.setattr(repeats, "_store", full)
    with pytest.raises(RuntimeError, match="disk"):
        client.post(NEW, json={"title": "Never"}, headers=_key())
    assert _one("SELECT COUNT(*) FROM productions WHERE title = 'Never'") == 0


def test_a_turn_is_paid_once(client, db, model) -> None:
    pid = client.post(NEW, json={"title": "Once"}).json()["production_id"]
    key, talk = _key(), f"{NEW}/{pid}/producer"
    # A corrected provider key does not make it another request, and is not kept.
    first = client.post(talk, json={"message": "A boat", "vault": {"k": "one"}}, headers=key)
    again = client.post(talk, json={"message": "A boat", "vault": {"k": "sesame"}}, headers=key)
    assert first.status_code == 200 and first.json() == again.json()
    assert model.calls == 1
    assert _one("SELECT COUNT(*) FROM studio_spend_reservations") == 1
    assert len(sp.get_production(None, pid)["metadata"]["producer"]["chat"]) == 2
    assert "sesame" not in _one("SELECT string_agg(i::text, ' ') FROM studio_idempotency i")


def test_a_failure_after_paying_is_not_tried_again(client, db, model, monkeypatch) -> None:
    pid = client.post(NEW, json={"title": "Once"}).json()["production_id"]
    key, talk = _key(), f"{NEW}/{pid}/producer"
    save = sp.update_production

    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("the database is full")

    monkeypatch.setattr(sp, "update_production", broken)
    with pytest.raises(RuntimeError):
        client.post(talk, json={"message": "A boat"}, headers=key)
    monkeypatch.setattr(sp, "update_production", save)
    again = client.post(talk, json={"message": "A boat"}, headers=key)
    assert again.status_code == 409 and "may already have cost something" in again.json()["detail"]
    assert model.calls == 1
    # The person looked, and asks for it anew.
    assert client.post(talk, json={"message": "A boat"}, headers=_key()).status_code == 200
    assert model.calls == 2


def test_a_refusal_that_cost_nothing_is_forgotten(client, db) -> None:
    pid = client.post(NEW, json={"title": "Once", "brief": GOOD_BRIEF}).json()["production_id"]
    key, lock = _key(), f"{NEW}/{pid}/lock-brief"
    body = {"cost_cap_usd": 500, "rights_override_note": ""}
    refused = client.post(lock, json=body, headers=key)
    assert refused.status_code == 409 and "idempotency-replayed" not in refused.headers
    asyncio.run(_clear(pid))
    assert client.post(lock, json=body, headers=key).status_code == 200


async def _clear(pid: str) -> None:
    rights = importlib.import_module("orchestrator.studio.rights")
    brief = sp.get_production(None, pid)["brief"]
    review = rights.RightsReview(digest=rights.text_digest(brief), checked_by="model")
    sp.update_production(None, pid, metadata={"rights_review": review.to_dict()})


def test_a_changed_brief_needs_a_new_rights_check(client, db, monkeypatch) -> None:
    async def same(**_kwargs: Any) -> Any:
        return {"reply": "Yes.", "brief_updates": {"logline": "A boat"}}, "gemini", "m", "r"

    monkeypatch.setattr(llm, "_call_with_agent_system", same)
    pid = client.post(NEW, json={"title": "Once"}).json()["production_id"]
    talk = f"{NEW}/{pid}/producer"

    def checked() -> Any:
        return sp.get_production(None, pid)["metadata"].get("rights_review")

    assert client.post(talk, json={"message": "A boat"}, headers=_key()).status_code == 200
    asyncio.run(_clear(pid))
    # The same brief again: the check still holds.
    assert client.post(talk, json={"message": "Hello"}, headers=_key()).status_code == 200
    assert checked()["clear"] is True
    brief = {**sp.get_production(None, pid)["brief"], "tone": "A real celebrity sails"}
    sp.update_production(None, pid, brief=brief)
    assert client.post(talk, json={"message": "Hello"}, headers=_key()).status_code == 200
    assert checked() is None


def test_the_second_waits_for_the_first(client, db, model) -> None:
    pid = client.post(NEW, json={"title": "Once"}).json()["production_id"]
    key, talk = _key(), f"{NEW}/{pid}/producer"

    async def both() -> tuple[httpx.Response, ...]:
        model.go_on, model.reached = asyncio.Event(), asyncio.Event()
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as api:

            def send() -> Any:
                return asyncio.create_task(api.post(talk, json={"message": "hi"}, headers=key))

            first = send()
            await model.reached.wait()
            busy = await send()
            repeats.WAIT_S = 10
            waiting = send()
            await asyncio.sleep(0.3)
            model.go_on.set()
            return busy, await first, await waiting

    busy, first, waited = asyncio.run(both())
    assert busy.status_code == 409 and int(busy.headers["retry-after"]) >= 1
    assert "still working on it" in busy.json()["detail"]
    assert first.status_code == 200 and waited.json() == first.json()
    assert waited.headers["idempotency-replayed"] == "true" and model.calls == 1


def _begin(request_id: str = "r1", fingerprint: str = "f") -> Any:
    return repeats.begin(
        request_id, operation="POST /x", actor="t", production_id=None, fingerprint=fingerprint
    )


def test_a_key_outlives_a_crash_for_one_lease_only(db) -> None:
    rid = uuid.uuid4().hex
    first = _begin(rid)
    assert first.asked and not _begin(rid).asked  # it runs
    _expire()
    second = _begin(rid)
    assert second.asked.token > first.asked.token
    # The first one was only slow: it spends nothing any more, and its answer does not count.
    token = repeats.current.set(first.asked)
    try:
        with pytest.raises(fence.JobLost):
            spend.reserve_text(None, None, 0.1, purpose="test")
    finally:
        repeats.current.reset(token)
    assert _one("SELECT COUNT(*) FROM studio_spend_reservations") == 0
    assert not repeats.end(first.asked, 200, "{}")
    # The second one may have paid when it dies: nobody starts it again.
    token = repeats.current.set(second.asked)
    try:
        spend.reserve_text(None, None, 0.1, purpose="test")
    finally:
        repeats.current.reset(token)
    _expire()
    for _ in range(2):
        found = _begin(rid)
        assert found.asked is None and found.http_status == 409 and "cut short" in found.answer


def test_old_keys_and_long_answers_are_not_kept(client, db, monkeypatch) -> None:
    rid = uuid.uuid4().hex
    assert repeats.end(_begin(rid).asked, 200, '"' + "x" * repeats.MAX_ANSWER_BYTES + '"')
    assert _begin(rid).http_status == 200 and _begin(rid).answer is None
    monkeypatch.setattr(repeats, "MAX_ANSWER_BYTES", 10)
    key = _key()
    assert client.post(NEW, json={"title": "Long"}, headers=key).status_code == 201
    told = client.post(NEW, json={"title": "Long"}, headers=key)
    assert told.status_code == 409 and "already done" in told.json()["detail"]

    assert repeats.purge(None) == 0
    with sp.get_connection() as conn:
        conn.execute("UPDATE studio_idempotency SET created_at = NOW() - INTERVAL '25 hours'")
    assert _begin(rid, "another body").asked  # a day later the key is free
    assert repeats.purge(None) >= 1
    assert _one("SELECT COUNT(*) FROM studio_idempotency") == 1


def test_a_deleted_production_leaves_no_answers(client, db) -> None:
    made = client.post(NEW, json={"title": "A secret idea"}, headers=_key()).json()
    gone = f"{NEW}/{made['production_id']}"
    client.post(f"{gone}/trash", headers=_key())
    assert client.post(f"{gone}/delete-for-good", headers=_key()).status_code == 200
    kept = _one("SELECT COALESCE(string_agg(answer, ' '), '') FROM studio_idempotency")
    assert "A secret idea" not in kept


def test_a_key_that_cannot_be_looked_up_does_nothing(client, db, monkeypatch) -> None:
    bad = client.post(NEW, json={"title": "x"}, headers={**_key(), "Idempotency-Key": "two words"})
    assert bad.status_code == 400

    def away(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("no database")

    monkeypatch.setattr(repeats, "begin", away)
    refused = client.post(NEW, json={"title": "x"}, headers=_key())
    assert refused.status_code == 503 and refused.headers["retry-after"]
    assert _one("SELECT COUNT(*) FROM productions") == 0


@pytest.mark.timeout(120)
def test_a_killed_studio_does_not_pay_twice(live) -> None:
    """The process dies while the Producer thinks; the same request comes again."""
    live.start(LIVE_SLOW_MODEL_S="30")
    made = live.api.post(NEW, json={"title": "Once"})
    talk = f"{NEW}/{made.json()['production_id']}/producer"
    key = {"Idempotency-Key": "k"}
    with pytest.raises(httpx.HTTPError):
        live.api.post(talk, json={"message": "A boat"}, headers=key, timeout=1)
    assert live.count("studio_spend_reservations", "status = 'reserved'") == 1
    live.kill()
    live.start()
    answers: list[httpx.Response] = []

    def settled() -> bool:
        answers.append(live.api.post(talk, json={"message": "A boat"}, headers=key))
        return "still working" not in answers[-1].text

    live.until(settled, "the key stayed locked", 15)
    assert answers[-1].status_code == 409, answers[-1].text
    assert "may already have cost something" in json.loads(answers[-1].text)["detail"]
    assert live.count("studio_spend_reservations", "TRUE") == 1
    # Asked anew, it works as soon as the interrupted step is closed.
    live.until(
        lambda: live.api.post(talk, json={"message": "A boat"}).status_code == 200, "never again"
    )

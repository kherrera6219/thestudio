"""Long lists in pages, the trash, deleting for good, and what a restore may bring back (V026)."""

from __future__ import annotations

import asyncio
import dataclasses
import importlib
import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import httpx
import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "services"))

from test_studio_backup import studio  # noqa: F401
from test_studio_productions import GOOD_BRIEF, _make, _plan, db, pg_dsn  # noqa: F401
from test_studio_productions import client as _client  # noqa: F401

backup = importlib.import_module("orchestrator.studio_backup")
deletion = importlib.import_module("orchestrator.studio_deletion")
files = importlib.import_module("orchestrator.studio_files")
log = importlib.import_module("orchestrator.storage_audit")
main = importlib.import_module("orchestrator.main")
readiness = importlib.import_module("orchestrator.readiness")
object_store = importlib.import_module("orchestrator.object_store")
operations = importlib.import_module("orchestrator.routes.operations")
paging = importlib.import_module("orchestrator.storage_paging")
pr = importlib.import_module("orchestrator.studio.production_records")
references = importlib.import_module("orchestrator.studio_references")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
storage_takes = importlib.import_module("orchestrator.storage_takes")
storage_shots = importlib.import_module("orchestrator.storage_shots")
spend = importlib.import_module("orchestrator.storage_spend")
storage_jobs = importlib.import_module("orchestrator.storage_jobs")

SETTINGS = SimpleNamespace(object_storage_enabled=True)
OUT = "/internal/productions"


@pytest.fixture
def client(_client, monkeypatch):
    settings = dataclasses.replace(main.SETTINGS, object_storage_enabled=True)
    monkeypatch.setitem(main.app.state._state, "settings", settings)
    return _client


@pytest.fixture
def store(monkeypatch):
    """Object storage in memory, and the keys that were deleted."""
    kept: dict[str, bytes] = {}
    monkeypatch.setattr(
        object_store,
        "list_prefix",
        lambda _s, prefix: [(k, len(v)) for k, v in sorted(kept.items()) if k.startswith(prefix)],
    )
    monkeypatch.setattr(object_store, "delete_object", lambda _s, key: kept.pop(key, None) or True)
    return kept


def _file(store, pid: str, name: str, *, user: str | None = None, kind="image", role="") -> str:
    """Store a file of ``pid`` and record it, for ``user`` when another production uses it."""
    key = f"productions/{pid}/{kind}/{name}"
    store.setdefault(key, name.encode())
    storage_assets.record_asset(None, user or pid, kind=kind, role=role, uri=f"s3://studio/{key}")
    return key


def _trash_and_wait(pg_dsn, pid: str, days: float) -> None:
    deletion.move_to_trash(SETTINGS, pid)
    with psycopg.connect(pg_dsn) as conn:
        conn.execute(
            "UPDATE productions SET deleted_at = deleted_at - make_interval(secs => %s) "
            "WHERE production_id = %s",
            (days * 86_400, pid),
        )


def _all(call, **params) -> list[dict]:
    """Every page of a list, as the console reads it."""
    found, cursor = [], None
    while True:
        page = call(None, **params, cursor=cursor)
        found += page["productions"]
        cursor = page["next_cursor"]
        if cursor is None:
            return found


# ---------------------------------------------------------------------------
# Long lists
# ---------------------------------------------------------------------------


def test_every_one_of_301_productions_can_be_reached(db, pg_dsn, client, monkeypatch) -> None:
    async def ready(_app):
        return False, True

    monkeypatch.setattr(readiness, "ensure_runtime_ready", ready)
    oldest = _make(db, title="The very first")["production_id"]
    with psycopg.connect(pg_dsn) as conn:
        # Many with the same time: the order between those must be fixed too.
        conn.execute(
            """
            INSERT INTO productions (production_id, title, status, updated_at)
            SELECT 'many-' || n, 'Film ' || n, CASE WHEN n % 3 = 0 THEN 'delivered' ELSE 'draft' END,
                   NOW() + make_interval(mins => (n / 40)::int)
            FROM generate_series(1, 300) n
            """
        )
    seen, cursor = [], ""
    while True:
        page = client.get(f"{OUT}?summary=true&limit=50{cursor}").json()
        assert page["total"] == 301
        assert {k: n for k, n in page["status_counts"].items() if n} == {
            "draft": 201,
            "delivered": 100,
        }
        seen += [p["production_id"] for p in page["productions"]]
        if page["next_cursor"] is None:
            break
        cursor = f"&cursor={page['next_cursor']}"
        if len(seen) == 100:  # one that moves to the top is not shown twice, nor hides another
            sp.create_production(None, title="New meanwhile")
            with psycopg.connect(pg_dsn) as conn:
                conn.execute("DELETE FROM productions WHERE title = 'New meanwhile'")
    assert len(seen) == len(set(seen)) == 301 and seen[-1] == oldest
    assert client.get(f"{OUT}/{seen[-1]}").json()["title"] == "The very first"

    # The operations views count them all, and their feed goes on past one page too.
    counts = client.get("/internal/operations/summary").json()
    assert counts["production_status_counts"]["draft"] == 201, counts
    assert len(client.get("/internal/operations/events?limit=1000").json()) == 301
    first = client.get("/internal/operations/events?limit=200").json()
    rest = client.get(f"/internal/operations/events?limit=200&cursor={first[-1]['cursor']}").json()
    assert {e["production_id"] for e in first + rest} == set(seen) and len(rest) == 101


def test_search_and_status_together(db) -> None:
    for title in ("100% Boat", "Boat 1000", "boat_house", "Tea"):
        _make(db, title=title, brief={})
    delivered = _make(db, title="Boat, done", brief={})["production_id"]
    with db() as conn:
        conn.execute(
            "UPDATE productions SET status = 'delivered' WHERE production_id = %s", (delivered,)
        )

    def titles(**wanted) -> set[str]:
        page = sp.page_productions(None, sp.Wanted(**wanted), limit=50)
        assert page["total"] == len(page["productions"])
        return {p["title"] for p in page["productions"]}

    assert titles(query="BOAT") == {"100% Boat", "Boat 1000", "boat_house", "Boat, done"}
    assert titles(query="100%") == {"100% Boat"} and titles(query="t_h") == {"boat_house"}
    assert titles(query="boat", status="delivered") == {"Boat, done"}
    assert titles(query="done", status="in_review,delivered") == {"Boat, done"}
    assert len(titles(status="draft,delivered")) == 5
    with pytest.raises(pr.ProductionError, match="bogus"):
        titles(status="draft,bogus")


@pytest.mark.parametrize("cursor", ["x", "%%%", "MjAyNi0wMS0wMXxh", "w6nDqQ"])
def test_a_wrong_page_address_is_refused(db, client, cursor) -> None:
    for path in (OUT, f"{OUT}/p1/assets", "/internal/operations/events"):
        answer = client.get(path, params={"cursor": cursor})
        assert answer.status_code == 400 and "first page" in answer.json()["detail"], path


def test_fifty_short_entries_stay_under_50_kb(db, client) -> None:
    """With briefs and reports as a real two-minute film has them."""
    brief = {
        **GOOD_BRIEF,
        "characters": [{"name": f"P{n}", "description": "x" * 600} for n in range(12)],
    }
    report = {"shots": [{"id": f"s{n}", "notes": "y" * 400} for n in range(80)]}
    for n in range(50):
        made = _make(db, title=f"Production {n}: " + "a long title " * 6, brief=brief)
        with db() as conn:
            conn.execute(
                "UPDATE productions SET metadata_json = %s::jsonb WHERE production_id = %s",
                (
                    json.dumps({"qc": report, "sample": True, "pipeline": {"status": "failed"}}),
                    made["production_id"],
                ),
            )
    whole = client.get(f"{OUT}?limit=50")
    short = client.get(f"{OUT}?limit=50&summary=true")
    assert len(whole.content) > 1_000_000 and len(short.content) < 50_000
    assert short.json()["count"] == 50
    entry = short.json()["productions"][0]
    assert "brief" not in entry and "metadata" not in entry
    assert entry["sample"] is True and entry["run_status"] == "failed"


def test_assets_come_in_pages(db, client) -> None:
    pid = _make(db)["production_id"]
    for n in range(7):
        storage_assets.record_asset(None, pid, kind="image", uri=f"s3://studio/{n}.png")
    seen, cursor = [], {}
    while True:
        page = client.get(f"{OUT}/{pid}/assets", params={"limit": 3, **cursor}).json()
        assert page["total"] == 7
        seen += [a["uri"][12] for a in page["assets"]]
        if page["next_cursor"] is None:
            break
        cursor = {"cursor": page["next_cursor"]}
    assert "".join(seen) == "6543210"


# ---------------------------------------------------------------------------
# The trash
# ---------------------------------------------------------------------------


def test_the_trash_hides_everything_and_undo_brings_it_back(db, client) -> None:
    pid = _make(db, brief={**GOOD_BRIEF, "series": "Boats"})["production_id"]
    storage_shots.replace_shot_plan(None, pid, _plan())
    asset = storage_assets.record_asset(
        None,
        pid,
        kind="image",
        role="character_ref",
        uri=f"s3://studio/productions/{pid}/image/a.png",
        metadata={"subject": "character:pip"},
    )["asset_id"]
    before = client.get(f"{OUT}/{pid}").json()

    trashed = client.post(f"{OUT}/{pid}/trash").json()
    assert trashed["days_left"] == 30 and trashed["title"] == "Paper Boat"
    assert client.post(f"{OUT}/{pid}/trash").json()["deleted_at"] == trashed["deleted_at"]

    page = client.get(OUT).json()
    assert page["productions"] == [] and page["total"] == 0
    assert not any(page["status_counts"].values())
    assert sp.list_productions(None, limit=None, summary=True) == []
    assert client.get("/internal/operations/events").json() == []
    assert client.get("/internal/studio/references").json()["results"] == []
    assert storage_assets.list_reference_assets(None, series="Boats") == []
    assert storage_takes.list_takes(None, pid, "s1") == []

    # Nothing opens, changes or pays for it, and the answer says where it is.
    plan = {"scenes": _plan()}
    asked = [
        ("GET", "", None),
        ("GET", "/export", None),
        ("GET", "/masters", None),
        ("GET", "/acts", None),
        ("GET", "/bible", None),
        ("GET", "/status-sheet", None),
        ("GET", "/creative-record", None),
        ("GET", "/estimate", None),
        ("GET", "/changes", None),
        ("GET", "/produce", None),
        ("GET", "/shoot", None),
        ("GET", "/render", None),
        ("GET", f"/assets/{asset}/content", None),
        ("GET", f"/masters/{asset}/provenance", None),
        ("PATCH", "", {"title": "Changed"}),
        ("PUT", "/shot-plan", plan),
        ("POST", "/assets", {"kind": "image", "uri": "s3://studio/b.png"}),
        ("POST", "/producer", {"message": "hi"}),
        ("POST", "/lock-brief", {"cost_cap_usd": 50}),
        ("POST", "/approve-estimate", {"cost_cap_usd": 50}),
        ("POST", "/script", {}),
        ("POST", "/produce", {}),
        ("POST", "/shoot", {}),
        ("POST", "/render", {}),
        ("POST", "/stop", {}),
        ("POST", "/review", {"decision": "approve"}),
        ("POST", "/changes", {"vault": {"gemini_api_key": "none"}}),
        ("POST", "/cleanup", {}),
        ("PATCH", "/takes/t1", {"score": 1}),
    ]
    for method, path, body in asked:
        answer = client.request(method, f"{OUT}/{pid}{path}", json=body)
        assert answer.status_code == 410, (method, path, answer.status_code, answer.text)
        assert "in the trash" in answer.json()["detail"]
    with pytest.raises(LookupError, match="trash"):
        storage_jobs.claim(None, pid, "pipeline", owner="x")
    for reserve in (spend.reserve, spend.reserve_text):
        with pytest.raises((LookupError, pr.ProductionError)):
            reserve(None, pid, 1.0, purpose="x")

    listed = client.get(f"{OUT}?trash=true").json()
    assert listed["trash_days"] == 30 and listed["total"] == 1
    assert listed["productions"][0]["days_left"] == 30

    assert client.post(f"{OUT}/{pid}/restore").json()["title"] == "Paper Boat"
    after = client.get(f"{OUT}/{pid}").json()
    assert {**after, "updated_at": None} == {**before, "updated_at": None}
    assert client.get(f"{OUT}?trash=true").json()["productions"] == []
    actions = [e["action"] for e in log.list_entries(None, production_id=pid)["entries"]]
    assert actions[:2] == ["production_untrashed", "production_trashed"]
    assert actions.count("production_trashed") == 1


def test_a_production_at_work_stays(db, client) -> None:
    pid = _make(db)["production_id"]
    job = storage_jobs.claim(None, pid, "pipeline", owner="x")
    storage_jobs.renew(None, job, step="filming the shots")
    refused = client.post(f"{OUT}/{pid}/trash")
    assert refused.status_code == 409
    assert "still working" in refused.json()["detail"] and "filming" in refused.json()["detail"]
    storage_jobs.finish(None, job, "finished")

    # A single text call is not a job, but its answer is paid for.
    open_order = spend.reserve_text(None, pid, 0.5, purpose="producer")
    refused = client.post(f"{OUT}/{pid}/trash")
    assert refused.status_code == 409 and "still answering" in refused.json()["detail"]
    spend.settle_text(None, open_order["reservation_id"], 0.1)
    assert client.post(f"{OUT}/{pid}/trash").status_code == 200


def test_a_job_whose_process_is_gone_does_not_hold_it(db, client) -> None:
    pid = _make(db)["production_id"]
    storage_jobs.claim(None, pid, "pipeline", owner="gone")
    with db() as conn:
        conn.execute("UPDATE studio_jobs SET lease_until = NOW() - interval '1 second'")
    assert client.post(f"{OUT}/{pid}/trash").status_code == 200


@pytest.mark.parametrize(
    ("raw", "days"),
    [("", 30), ("7", 7), ("0", None), ("-3", None), ("3O", None), ("99999", None)],
)
def test_a_wrong_number_of_days_deletes_nothing(db, pg_dsn, store, monkeypatch, raw, days) -> None:
    monkeypatch.setenv("STUDIO_TRASH_DAYS", raw)
    assert deletion.trash_days() == days
    pid = _make(db)["production_id"]
    _trash_and_wait(pg_dsn, pid, 3650)
    assert deletion.purge_expired(SETTINGS)["productions"] == (1 if days else 0)


# ---------------------------------------------------------------------------
# For good
# ---------------------------------------------------------------------------


def test_after_its_time_rows_and_files_go_and_the_books_stay(db, pg_dsn, store) -> None:
    pid = _make(db, title="Old")["production_id"]
    young = _make(db, title="Young")["production_id"]
    sp.lock_production_brief(None, pid, cost_estimate_usd=16, cost_cap_usd=25)
    storage_shots.replace_shot_plan(None, pid, _plan())
    paid = spend.reserve(None, pid, 3.0)
    spend.settle_without_asset(None, pid, paid["reservation_id"], 2.5, note="lost")
    month = spend.spend_summary(None)
    gone = _file(store, pid, "clip.mp4", kind="video")
    manifest = f"productions/{pid}/provenance/m.json"  # only an asset's metadata names it
    store[manifest] = b"{}"
    other = _file(store, young, "clip.mp4", kind="video")
    entries = len(log.list_entries(None, production_id=pid)["entries"])

    _trash_and_wait(pg_dsn, pid, 29.9)
    _trash_and_wait(pg_dsn, young, 1)
    assert deletion.purge_expired(SETTINGS)["productions"] == 0
    _trash_and_wait(pg_dsn, pid, 0.2)
    done = deletion.purge_expired(SETTINGS)
    assert done == {"productions": 1, "files": 2, "failed": 0, "more": False}
    assert gone not in store and manifest not in store and other in store

    with psycopg.connect(pg_dsn) as conn:
        for table in ("productions", "production_scenes", "production_shots", "production_assets"):
            left = conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE production_id = %s", (pid,)
            ).fetchone()
            assert left == (0,), table
        assert conn.execute(
            "SELECT files_done_at IS NOT NULL FROM studio_deleted_productions "
            "WHERE production_id = %s",
            (pid,),
        ).fetchone() == (True,)
    assert spend.spend_summary(None) == month and month["settled_usd"] == 2.5
    history = [e["action"] for e in log.list_entries(None, production_id=pid)["entries"]]
    assert len(history) == entries + 3
    assert history[:2] == ["production_files_deleted", "production_deleted"]
    assert log.verify(None)["state"] == "verified"
    assert deletion.why_gone(None, pid) == "This production was deleted for good."
    # The id is not used again, and a second pass finds nothing.
    assert deletion.purge_expired(SETTINGS)["productions"] == 0


def test_only_what_is_in_the_trash_can_be_deleted_for_good(db, client, store) -> None:
    pid = _make(db)["production_id"]
    key = _file(store, pid, "a.png")
    refused = client.post(f"{OUT}/{pid}/delete-for-good")
    assert refused.status_code == 409 and "in the trash" in refused.json()["detail"]
    assert client.post(f"{OUT}/{pid}/trash").status_code == 200

    async def delete() -> None:
        transport = httpx.ASGITransport(main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://studio") as http:
            for _ in range(2):  # asked twice, for example with a double click
                answer = await http.post(f"{OUT}/{pid}/delete-for-good")
                assert answer.json() == {"production_id": pid, "deleted": True}
            await asyncio.gather(*main.app.state.deletion_tasks)

    asyncio.run(delete())
    assert key not in store
    assert client.post(f"{OUT}/{pid}/restore").status_code == 404
    assert client.get(f"{OUT}/{pid}").status_code == 410
    assert client.get(f"{OUT}/never-made").status_code == 404
    assert client.post(f"{OUT}/never-made/delete-for-good").status_code == 404


def _delete(pid: str) -> None:
    deletion.move_to_trash(SETTINGS, pid)
    deletion.delete_for_good(SETTINGS, pid)


def test_a_picture_goes_with_the_last_production_that_uses_it(db, store) -> None:
    first, second, third = (_make(db)["production_id"] for _ in range(3))
    shared = _file(store, first, "pip.png")
    own = _file(store, first, "own.png")
    for later in (second, third):
        _file(store, first, "pip.png", user=later)
    _delete(first)
    deletion.purge_expired(SETTINGS)
    assert shared in store and own not in store
    # Kept, so another episode may start to use it as well; the other one may not.
    storage_assets.record_asset(None, third, kind="image", uri=f"s3://studio/{shared}")
    with pytest.raises(files.FileGone):
        storage_assets.record_asset(None, third, kind="image", uri=f"s3://studio/{own}")

    _delete(second)
    deletion.purge_expired(SETTINGS)
    assert shared in store
    _delete(third)
    deletion.purge_expired(SETTINGS)
    assert store == {}


def test_a_film_in_the_trash_still_holds_a_shared_picture(db, store) -> None:
    first, second = (_make(db)["production_id"] for _ in range(2))
    shared = _file(store, first, "pip.png")
    _file(store, first, "pip.png", user=second)
    deletion.move_to_trash(SETTINGS, second)
    _delete(first)
    deletion.purge_expired(SETTINGS)
    assert shared in store


def test_killed_anywhere_it_is_finished_later(db, store, monkeypatch) -> None:
    pid = _make(db)["production_id"]
    for n in range(5):
        _file(store, pid, f"{n}.png")
    _delete(pid)  # killed before the first file
    real = object_store.delete_object

    def dies(settings, key):
        if len(store) == 3:
            raise SystemExit("killed")
        return real(settings, key)

    monkeypatch.setattr(object_store, "delete_object", dies)
    with pytest.raises(SystemExit):
        deletion.purge_expired(SETTINGS)
    assert len(store) == 3
    monkeypatch.setattr(object_store, "delete_object", real)
    assert deletion.purge_expired(SETTINGS) == {
        "productions": 0,
        "files": 3,
        "failed": 0,
        "more": False,
    }
    assert store == {}


def test_a_step_does_a_limited_amount_and_one_failure_holds_nothing_up(
    db, store, monkeypatch
) -> None:
    monkeypatch.setattr(deletion, "PURGE_FILES", 2)
    broken, fine = (_make(db)["production_id"] for _ in range(2))
    for n in range(3):
        _file(store, fine, f"{n}.png")
    bad = _file(store, broken, "x.png")
    real = object_store.delete_object

    def down(settings, key):
        if key == bad:
            raise ConnectionError("store")
        return real(settings, key)

    monkeypatch.setattr(object_store, "delete_object", down)
    _delete(broken)
    _delete(fine)
    first = deletion.purge_expired(SETTINGS)
    assert first["files"] == 2 and first["failed"] <= 1 and first["more"]
    deletion.purge_expired(SETTINGS)
    assert set(store) == {bad}


def test_no_picture_is_deleted_while_another_production_starts_to_use_it(db, store) -> None:
    """Both at once, many times: either the picture stays, or its use is refused."""
    user = _make(db)["production_id"]
    for _ in range(25):
        owner = _make(db)["production_id"]
        key = _file(store, owner, "pip.png")
        deletion.move_to_trash(SETTINGS, owner)
        used: list[bool] = []
        start = threading.Barrier(2)

        def use(uri: str = f"s3://studio/{key}", used=used, start=start) -> None:
            start.wait()
            try:
                storage_assets.record_asset(None, user, kind="image", uri=uri)
                used.append(True)
            except files.FileGone:
                used.append(False)

        thread = threading.Thread(target=use)
        thread.start()
        start.wait()
        deletion.delete_for_good(SETTINGS, owner)
        deletion.clear_files(SETTINGS, owner)
        thread.join()
        assert used == [key in store]


def test_an_episode_makes_its_own_picture_when_the_old_one_is_gone(db, store) -> None:
    first, second = (_make(db)["production_id"] for _ in range(2))
    key = _file(store, first, "pip.png")
    listed = [{"uri": f"s3://studio/{key}", "production_id": first, "metadata": {}}]
    _delete(first)
    brief = SimpleNamespace(characters=[SimpleNamespace(name="Pip", description="a boat")])
    job = SimpleNamespace(name="Pip", subject="character:pip", role="character_ref")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(references.bible, "recurring_match", lambda *_a: listed[0])
        assert references._reuse_reference(None, second, brief, job, listed) is None


def test_files_wait_while_a_backup_or_restore_runs(db, store) -> None:
    pid = _make(db)["production_id"]
    key = _file(store, pid, "a.png")
    _delete(pid)
    job = storage_jobs.claim(None, None, "backup", owner="x")
    assert deletion.purge_expired(SETTINGS)["files"] == 0 and key in store
    storage_jobs.finish(None, job, "finished")
    assert deletion.purge_expired(SETTINGS)["files"] == 1


def test_the_studios_account_cannot_change_history(db) -> None:
    pid = _make(db)["production_id"]
    _delete(pid)
    with pytest.raises(psycopg.errors.InsufficientPrivilege), db() as conn:
        conn.execute("DELETE FROM studio_deleted_productions")


def test_an_old_backup_does_not_bring_a_deleted_production_back(studio, db, store) -> None:
    media = studio.media
    pid = _make(db, title="Deleted for good")["production_id"]
    trashed = _make(db, title="Was in the trash")["production_id"]
    keeper = _make(db, title="Kept")["production_id"]
    storage_shots.replace_shot_plan(None, pid, _plan())
    key = _file(media, pid, "a.png")
    sp.lock_production_brief(None, pid, cost_estimate_usd=16, cost_cap_usd=25)
    paid = spend.reserve(None, pid, 3.0)
    spend.settle_without_asset(None, pid, paid["reservation_id"], 2.5, note="lost")
    deletion.move_to_trash(SETTINGS, trashed)
    made = backup.create_backup(SETTINGS)

    _delete(pid)
    later = _make(db, title="Never in a backup")["production_id"]
    _delete(later)
    media.pop(key)
    month = spend.spend_summary(None)
    backup.restore_backup(SETTINGS, made["name"])

    found = {p["production_id"] for p in sp.list_productions(None, limit=None)}
    assert pid not in found and keeper in found
    assert spend.spend_summary(None)["settled_usd"] == month["settled_usd"]
    with db() as conn:
        gone = conn.execute(
            "SELECT production_id FROM studio_deleted_productions WHERE files_done_at IS NULL"
        ).fetchall()
        assert {row[0] for row in gone} == {pid, later}
        for table in ("production_shots", "production_assets"):
            row = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE production_id = %s", (pid,))
            assert row.fetchone() == (0,)
    # The restore put its picture back; it goes again with the next clean-up.
    assert key in media
    store.update(media)
    deletion.purge_expired(SETTINGS)
    assert key not in store
    assert log.list_entries(None, production_id=pid)["entries"][0]["action"] in {
        "production_deleted",
        "production_files_deleted",
    }
    assert log.verify(None)["state"] == "verified"


def test_a_backup_from_before_the_trash_restores(studio, db) -> None:
    made = backup.create_backup(SETTINGS)
    folder = studio.folder / made["name"]
    manifest = json.loads((folder / "manifest.json").read_text())
    tables = manifest["database"]["tables"]
    manifest["database"]["tables"] = [
        t for t in tables if t["table"] != "studio_deleted_productions"
    ]
    (folder / "manifest.json").write_text(json.dumps(manifest))
    pid = _make(db)["production_id"]
    _delete(pid)
    backup.restore_backup(SETTINGS, made["name"])
    assert deletion.why_gone(None, pid) == "This production was deleted for good."


def test_concurrent_purges_do_not_meet(db, pg_dsn, store) -> None:
    for _ in range(4):
        pid = _make(db)["production_id"]
        _file(store, pid, "a.png")
        _trash_and_wait(pg_dsn, pid, 31)

    async def both():
        return await asyncio.gather(
            *(asyncio.to_thread(deletion.purge_expired, SETTINGS) for _ in range(3))
        )

    done = asyncio.run(both())
    assert sum(r["productions"] for r in done) == 4 and all(not r["failed"] for r in done)
    deletion.purge_expired(SETTINGS)
    assert store == {}

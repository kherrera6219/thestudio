"""theStudio production records (build-out PR 1): rules, storage and API routes.

Storage and route tests run against a real PostgreSQL 16, because the module is
plain SQL (JSONB, FOR UPDATE, NUMERIC). The fixture uses ``STUDIO_PG_TEST_DSN``
when set, otherwise starts a throwaway cluster with the local ``initdb`` (the
GitHub ubuntu-24.04 runner ships PostgreSQL 16), and skips when neither works.
"""

from __future__ import annotations

import importlib
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

orchestrator_main = importlib.import_module("orchestrator.main")
_deps = importlib.import_module("orchestrator.routes._deps")
readiness = importlib.import_module("orchestrator.readiness")
orchestrator_auth = importlib.import_module("orchestrator.auth")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
storage_takes = importlib.import_module("orchestrator.storage_takes")
storage_shots = importlib.import_module("orchestrator.storage_shots")
pr = importlib.import_module("orchestrator.studio.production_records")
models = importlib.import_module("orchestrator.models")

MIGRATION_DIR = ROOT / "services" / "orchestrator" / "orchestrator" / "migrations"
STUDIO_MIGRATIONS = (
    "V015_productions.sql",
    "V016_studio_spend.sql",
    "V017_studio_benchmark.sql",
    "V018_knowledge_playbooks.sql",
    "V019_studio_text_spend.sql",
    "V020_spend_outlives_productions.sql",
    "V021_studio_spend_submission.sql",
    "V022_studio_jobs.sql",
    "V023_stop_requests.sql",
    "V025_studio_audit.sql",
    "V026_trash_and_tombstones.sql",
    "V027_studio_upkeep.sql",
    "V028_studio_idempotency.sql",
    "V029_job_reference.sql",
    "V030_large_library_indexes.sql",
)

APP_PASSWORD = "a-password-for-tests"

GOOD_BRIEF = {
    "logline": "A paper boat sails through a flooded city to find its maker.",
    "content_type": "narrative",
    "visual_style": "animation",
    "target_runtime_s": 90,
    "characters": [{"name": "Pip", "description": "a folded paper boat"}],
    "locations": ["flooded street"],
}


def _plan() -> list[dict]:
    return [
        {
            "id": "sc1",
            "title": "Launch",
            "shots": [
                {
                    "id": "s1",
                    "description": "Pip is set on the water",
                    "duration_s": 30,
                    "style": "animation",
                    "characters": ["Pip"],
                    "location": "flooded street",
                },
                {
                    "id": "s2",
                    "description": "Pip drifts past lamps",
                    "duration_s": 30,
                    "style": "animation",
                    "characters": ["Pip"],
                },
            ],
        },
        {
            "title": "Arrival",
            "shots": [{"description": "Pip reaches the workshop", "duration_s": 30}],
        },
    ]


# ---------------------------------------------------------------------------
# Pure rules
# ---------------------------------------------------------------------------


def test_transitions_follow_the_production_flow() -> None:
    pr.check_transition("draft", "brief_locked")
    pr.check_transition("brief_locked", "draft")
    pr.check_transition("in_review", "in_production")
    pr.check_transition("in_review", "delivered")
    pr.check_transition("draft", "draft")
    for current, target in [
        ("draft", "in_production"),
        ("delivered", "draft"),
        ("cancelled", "draft"),
        ("in_production", "brief_locked"),
    ]:
        with pytest.raises(pr.ProductionError):
            pr.check_transition(current, target)
    with pytest.raises(pr.ProductionError, match="unknown"):
        pr.check_transition("draft", "shipped")


def test_brief_lock_needs_brief_estimate_and_covering_cap() -> None:
    pr.check_brief_lock("draft", brief={"logline": "x"}, cost_estimate_usd=10, cost_cap_usd=12)
    with pytest.raises(pr.ProductionError, match="no brief"):
        pr.check_brief_lock("draft", brief={}, cost_estimate_usd=1, cost_cap_usd=1)
    with pytest.raises(pr.ProductionError, match="required"):
        pr.check_brief_lock("draft", brief={"a": 1}, cost_estimate_usd=None, cost_cap_usd=1)
    with pytest.raises(pr.ProductionError, match="below"):
        pr.check_brief_lock("draft", brief={"a": 1}, cost_estimate_usd=5, cost_cap_usd=4)
    with pytest.raises(pr.ProductionError):
        pr.check_brief_lock("in_production", brief={"a": 1}, cost_estimate_usd=1, cost_cap_usd=1)


def test_parse_shot_plan_derives_ids_and_validates() -> None:
    scenes = pr.parse_shot_plan(_plan())
    assert [scene.id for scene in scenes] == ["sc1", "sc002"]
    assert scenes[1].shots[0].id == "sc002-sh001"
    assert scenes[1].shots[0].style == "stylized"
    assert scenes[0].shots[0].characters == ["Pip"]

    bad_cases = [
        ([], "at least one scene"),
        ("nope", "at least one scene"),
        (["x"], "must be an object"),
        ([{"id": "a", "shots": []}], "at least one shot"),
        ([{"id": "a", "shots": ["x"]}], "must be an object"),
        ([{"id": "a", "shots": [{"duration_s": 2}]}], "description"),
        ([{"id": "a", "shots": [{"description": "d"}]}], "duration"),
        ([{"id": "a", "shots": [{"description": "d", "duration_s": 0}]}], "above zero"),
        ([{"id": "a", "shots": [{"description": "d", "duration_s": "inf"}]}], "above zero"),
        ([{"id": "a", "shots": [{"description": "d", "duration_s": 1, "style": "x"}]}], "style"),
        ([{"id": "a/b", "shots": [{"description": "d", "duration_s": 1}]}], "invalid scene id"),
        (
            [{"id": "a", "shots": [{"id": "a", "description": "d", "duration_s": 1}]}],
            "duplicate",
        ),
        (
            [
                {"id": "a", "shots": [{"description": "d", "duration_s": 1}]},
                {"id": "a", "shots": [{"description": "d", "duration_s": 1}]},
            ],
            "duplicate",
        ),
    ]
    for raw, message in bad_cases:
        with pytest.raises(pr.ProductionError, match=message):
            pr.parse_shot_plan(raw)


def test_plan_limits(monkeypatch) -> None:
    monkeypatch.setattr(pr, "MAX_SCENES", 1)
    with pytest.raises(pr.ProductionError, match="at most 1 scenes"):
        pr.parse_shot_plan(_plan())
    monkeypatch.setattr(pr, "MAX_SCENES", 500)
    monkeypatch.setattr(pr, "MAX_SHOTS", 2)
    with pytest.raises(pr.ProductionError, match="at most 2 shots"):
        pr.parse_shot_plan(_plan())


def test_rows_ids_warnings_and_money_helpers() -> None:
    scenes = pr.parse_shot_plan(_plan())
    scene_rows = pr.scene_rows("prod-1", scenes)
    shot_rows = pr.shot_rows("prod-1", scenes)
    assert scene_rows[0] == ("prod-1:sc1", "prod-1", 1, "Launch", {})
    assert shot_rows[0][0] == "prod-1:s1" and shot_rows[0][2] == "prod-1:sc1"
    assert shot_rows[1][7] is None  # no location on the second shot
    assert pr.plan_id("prod-1:s1") == "s1" and pr.plan_id("plain") == "plain"
    assert pr.plan_warnings(scenes, None) == []
    assert pr.plan_warnings(scenes, 90) == []
    assert pr.plan_warnings(scenes, 300)

    assert pr.clean_money(None, "x") is None and pr.clean_money("", "x") is None
    assert pr.clean_money("1.23456", "x") == 1.2346
    for bad in ("abc", -1, float("nan")):
        with pytest.raises(pr.ProductionError):
            pr.clean_money(bad, "x")
    assert pr.clean_tier("film") == "feature"
    with pytest.raises(pr.ProductionError):
        pr.clean_tier("mega")
    assert pr.remaining_budget(None, 3) is None
    assert pr.remaining_budget(10, 12) == 0.0
    pr.check_spend(None, 100, 5)
    pr.check_spend(10, 9, 0)
    pr.check_spend(10, 5, 5)
    with pytest.raises(pr.ProductionError, match="over the approved cap"):
        pr.check_spend(10, 6, 5)


def test_take_status_asset_kind_and_uri_rules() -> None:
    assert pr.check_take_status("Selected") == "selected"
    assert pr.check_asset_kind("VIDEO") == "video"
    assert pr.check_asset_uri("s3://studio/prod-1/clip.mp4") == "s3://studio/prod-1/clip.mp4"
    with pytest.raises(pr.ProductionError):
        pr.check_take_status("done")
    with pytest.raises(pr.ProductionError):
        pr.check_asset_kind("hologram")
    for bad in ("", "/etc/passwd", "file:///x", "a/../b", "\\\\host\\share", "x" * 2000):
        with pytest.raises(pr.ProductionError):
            pr.check_asset_uri(bad)
    with pytest.raises(pr.ProductionError):
        pr.clean_id("bad id", "x")


# ---------------------------------------------------------------------------
# Real PostgreSQL
# ---------------------------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _find_pg_bin() -> Path | None:
    initdb = shutil.which("initdb")
    if initdb:
        return Path(initdb).parent
    for candidate in sorted(Path("/usr/lib/postgresql").glob("*/bin"), reverse=True):
        if (candidate / "initdb").exists():
            return candidate
    return None


@pytest.fixture(scope="module")
def pg_dsn():
    psycopg = pytest.importorskip("psycopg")
    dsn = os.environ.get("STUDIO_PG_TEST_DSN", "").strip()
    tmpdir = None
    pg_bin = None
    if not dsn:
        pg_bin = _find_pg_bin()
        if pg_bin is None or not hasattr(os, "geteuid") or os.geteuid() == 0:
            pytest.skip("no PostgreSQL available (set STUDIO_PG_TEST_DSN)")
        tmpdir = tempfile.mkdtemp(prefix="studio-pg-")
        data = Path(tmpdir) / "data"
        port = _free_port()
        subprocess.run(
            [str(pg_bin / "initdb"), "-D", str(data), "-U", "postgres", "-A", "trust"],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            [
                str(pg_bin / "pg_ctl"),
                "-D",
                str(data),
                "-w",
                "-l",
                str(Path(tmpdir) / "pg.log"),
                "-o",
                f"-p {port} -k {tmpdir} -c listen_addresses=''",
                "start",
            ],
            check=True,
            capture_output=True,
        )
        dsn = f"host={tmpdir} port={port} user=postgres dbname=postgres"
    db_name = f"studio_test_{os.getpid()}"
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {db_name}")
        admin.execute(f"CREATE DATABASE {db_name}")
    test_dsn = f"{dsn} dbname={db_name}"
    with psycopg.connect(test_dsn) as conn:
        for _round in range(2):  # the second round proves they are idempotent
            for name in STUDIO_MIGRATIONS:
                conn.execute((MIGRATION_DIR / name).read_text(encoding="utf-8"))
    role = f"{db_name}_app"
    core = importlib.import_module("orchestrator.storage_core")
    access = importlib.import_module("orchestrator.database_access")
    both = SimpleNamespace(
        postgres_url=f"{test_dsn} user={role} password={APP_PASSWORD}",
        migration_postgres_url=test_dsn,
    )
    assert access.apply(both, connect=core.db_connect)
    try:
        yield test_dsn
    finally:
        with psycopg.connect(dsn, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {db_name} WITH (FORCE)")
            admin.execute(f"DROP ROLE IF EXISTS {role}")
        if tmpdir and pg_bin:
            subprocess.run(
                [
                    str(pg_bin / "pg_ctl"),
                    "-D",
                    str(Path(tmpdir) / "data"),
                    "-m",
                    "immediate",
                    "stop",
                ],
                capture_output=True,
            )
            shutil.rmtree(tmpdir, ignore_errors=True)


def limited(owner_dsn: str) -> str:
    """The address of the studio's own account in a database of these tests."""
    name = owner_dsn.rsplit("dbname=", 1)[1]
    return f"{owner_dsn} user={name}_app password={APP_PASSWORD}"


@pytest.fixture
def db(pg_dsn):
    """The app's own connection pool and limited account, as in the installed studio."""
    import psycopg

    core = importlib.import_module("orchestrator.storage_core")
    with psycopg.connect(pg_dsn) as conn:
        conn.execute("TRUNCATE productions, studio_benchmark_runs, knowledge_packs CASCADE")
        conn.execute("TRUNCATE studio_spend_reservations, studio_deleted_productions")
    core.close_connection_pool()
    core.init_connection_pool(
        SimpleNamespace(postgres_url=limited(pg_dsn), db_pool_min_size=1, db_pool_max_size=10)
    )
    yield core.get_connection
    core.close_connection_pool()


def _make(db, **overrides):
    payload = {
        "title": "Paper Boat",
        "tier": "short",
        "brief": dict(GOOD_BRIEF),
        "target_runtime_s": 90.0,
    }
    payload.update(overrides)
    return sp.create_production(None, **payload)


def test_storage_production_lifecycle(db) -> None:
    prod = _make(db, project_id="proj-1", metadata={"source": "test"})
    pid = prod["production_id"]
    assert prod["status"] == "draft" and prod["cost_actual_usd"] == 0.0
    assert prod["cost_remaining_usd"] is None and prod["brief_locked_at"] is None
    assert sp.get_production(None, "missing") is None
    assert [p["production_id"] for p in sp.list_productions(None, project_id="proj-1")] == [pid]
    assert sp.list_productions(None, status="delivered") == []
    with pytest.raises(pr.ProductionError):
        sp.list_productions(None, status="bogus")
    with pytest.raises(pr.ProductionError):
        _make(db, title="  ")

    renamed = sp.update_production(None, pid, title="Paper Boat II", metadata={"note": "x"})
    assert renamed["title"] == "Paper Boat II" and renamed["metadata"]["note"] == "x"
    with pytest.raises(pr.ProductionError, match="lock endpoint"):
        sp.update_production(None, pid, status="brief_locked")
    with pytest.raises(pr.ProductionError, match="needs a title"):
        sp.update_production(None, pid, title=" ")
    with pytest.raises(LookupError):
        sp.update_production(None, "missing", title="x")

    with pytest.raises(pr.ProductionError, match="below"):
        sp.lock_production_brief(None, pid, cost_estimate_usd=20, cost_cap_usd=10)
    locked = sp.lock_production_brief(None, pid, cost_estimate_usd=16, cost_cap_usd=25)
    assert locked["status"] == "brief_locked" and locked["brief_locked_at"]
    assert locked["cost_remaining_usd"] == 25.0
    assert locked["metadata"]["brief_locked_by"] == "the studio"
    with pytest.raises(pr.ProductionError, match="only change while"):
        sp.update_production(None, pid, brief={"logline": "new"})

    metrics = importlib.import_module("orchestrator.orchestrator_metrics")

    def _moves(from_status: str, to_status: str) -> float:
        return metrics.PRODUCTION_TRANSITIONS_TOTAL.labels(
            from_status=from_status, to_status=to_status
        )._value.get()

    reopen_before = _moves("brief_locked", "draft")
    lock_before = _moves("draft", "brief_locked")
    reopened = sp.update_production(None, pid, status="draft")
    assert reopened["brief_locked_at"] is None
    sp.lock_production_brief(None, pid, cost_estimate_usd=16, cost_cap_usd=25)
    assert _moves("brief_locked", "draft") == reopen_before + 1
    assert _moves("draft", "brief_locked") == lock_before + 1
    running = sp.update_production(None, pid, status="in_production", mission_id="mission-9")
    assert running["mission_id"] == "mission-9"
    with pytest.raises(pr.ProductionError):
        sp.update_production(None, pid, status="draft")


def test_storage_shot_plan_assets_and_takes(db) -> None:
    pid = _make(db)["production_id"]
    other = _make(db, title="Other")["production_id"]
    summary = storage_shots.replace_shot_plan(None, pid, _plan())
    assert summary == {
        "production_id": pid,
        "scene_count": 2,
        "shot_count": 3,
        "runtime_s": 90.0,
        "warnings": [],
    }
    storage_shots.replace_shot_plan(None, pid, _plan())  # replace is whole-plan and repeatable
    storage_shots.replace_shot_plan(None, other, _plan())  # same plan ids in another production
    scenes = storage_shots.get_shot_plan(None, pid)
    assert [scene["id"] for scene in scenes] == ["sc1", "sc002"]
    assert [shot["id"] for shot in scenes[0]["shots"]] == ["s1", "s2"]
    assert scenes[0]["shots"][0]["characters"] == ["Pip"]
    assert scenes[1]["shots"][0]["scene_id"] == "sc002"

    sp.lock_production_brief(None, pid, cost_estimate_usd=2, cost_cap_usd=3)
    sp.update_production(None, pid, status="in_production")
    with pytest.raises(pr.ProductionError, match="cannot change"):
        storage_shots.replace_shot_plan(None, pid, _plan())

    ref = storage_assets.record_asset(
        None,
        pid,
        kind="image",
        uri="s3://studio/pip.png",
        role="character_ref",
        cost_usd=0.04,
        width=1024,
        height=1024,
    )
    assert ref["shot_id"] is None and ref["cost_usd"] == 0.04
    clip = storage_assets.record_asset(
        None,
        pid,
        kind="video",
        uri="prod/s1/take1.mp4",
        shot_plan_id="s1",
        cost_usd=1.0,
        duration_s=8,
        provider="dry-run",
    )
    assert clip["shot_id"] == "s1"
    with pytest.raises(LookupError):
        storage_assets.record_asset(None, pid, kind="video", uri="x.mp4", shot_plan_id="nope")
    with pytest.raises(pr.ProductionError, match="over the approved cap"):
        storage_assets.record_asset(None, pid, kind="video", uri="x.mp4", cost_usd=5)
    assert len(storage_assets.list_assets(None, pid)) == 2
    assert [a["kind"] for a in storage_assets.list_assets(None, pid, kind="video")] == ["video"]

    t1 = storage_takes.record_take(
        None,
        pid,
        "s1",
        provider="dry-run",
        prompt="Pip launches",
        status="succeeded",
        asset_id=clip["asset_id"],
        cost_usd=0.5,
    )
    t2 = storage_takes.record_take(None, pid, "s1", status="running")
    assert (t1["take_number"], t2["take_number"]) == (1, 2)
    assert sp.get_production(None, pid)["cost_actual_usd"] == pytest.approx(1.54)
    with pytest.raises(pr.ProductionError, match="record the take first"):
        storage_takes.record_take(None, pid, "s1", status="selected")
    with pytest.raises(LookupError):
        storage_takes.record_take(None, pid, "nope")
    with pytest.raises(LookupError):
        storage_takes.record_take(None, pid, "s1", asset_id="asset-missing")
    with pytest.raises(pr.ProductionError, match="over the approved cap"):
        storage_takes.record_take(None, pid, "s2", cost_usd=2)

    with pytest.raises(pr.ProductionError, match="only a succeeded"):
        storage_takes.update_take(None, pid, t2["take_id"], status="selected")
    chosen = storage_takes.update_take(
        None, pid, t1["take_id"], status="selected", score=0.9, review_notes="Keeps Pip on model"
    )
    assert chosen["status"] == "selected" and chosen["score"] == 0.9
    shot = storage_shots.get_shot_plan(None, pid)[0]["shots"][0]
    assert shot["selected_take_id"] == t1["take_id"] and shot["status"] == "approved"

    storage_takes.update_take(None, pid, t2["take_id"], status="succeeded")
    storage_takes.update_take(None, pid, t2["take_id"], status="selected")
    takes = {t["take_id"]: t["status"] for t in storage_takes.list_takes(None, pid, "s1")}
    assert takes == {t1["take_id"]: "succeeded", t2["take_id"]: "selected"}

    storage_takes.update_take(None, pid, t2["take_id"], status="rejected")
    shot = storage_shots.get_shot_plan(None, pid)[0]["shots"][0]
    assert shot["selected_take_id"] is None and shot["status"] == "generated"
    with pytest.raises(LookupError):
        storage_takes.update_take(None, pid, "take-missing", status="failed")
    with pytest.raises(LookupError):
        storage_takes.update_take(None, other, t1["take_id"], status="failed")

    sp.update_production(None, pid, status="cancelled")
    with pytest.raises(pr.ProductionError, match="cancelled"):
        storage_takes.record_take(None, pid, "s1")


# ---------------------------------------------------------------------------
# API routes
# ---------------------------------------------------------------------------


@pytest.fixture
def client(monkeypatch):
    app = orchestrator_main.app
    auth = orchestrator_auth.AuthContext(api_key="k", roles={"admin", "internal", "mutate", "read"})
    for dep in (
        _deps.MUTATION_AUTH,
        _deps.INTERNAL_AUTH,
        _deps.READ_AUTH,
    ):
        app.dependency_overrides[dep] = lambda: auth

    async def _ready(_app):
        return True, True

    monkeypatch.setattr(readiness, "ensure_db_ready", _ready)
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_routes_validate_before_touching_storage(client) -> None:
    assert client.get("/internal/productions?status=bogus").status_code == 400
    assert (
        client.post("/internal/productions", json={"title": "x", "tier": "mega"}).status_code == 400
    )
    assert client.get("/internal/productions/bad%20id").status_code == 400
    bad_plan = {"scenes": [{"id": "a", "shots": [{"description": "d"}]}]}
    assert client.put("/internal/productions/p1/shot-plan", json=bad_plan).status_code == 400
    bad_asset = {"kind": "video", "uri": "/etc/passwd"}
    assert client.post("/internal/productions/p1/assets", json=bad_asset).status_code == 400


@pytest.mark.parametrize(
    "body",
    [
        '{"title": "a\\u0000b"}',
        '{"title": "x", "metadata": {"note": "\\u0000"}}',
        '{"title": "a\\ud800b"}',
    ],
)
def test_text_that_cannot_be_saved_is_the_callers_mistake(client, db, body) -> None:
    headers = {"content-type": "application/json"}
    answer = client.post("/internal/productions", content=body, headers=headers)
    assert answer.status_code == 400
    assert "can't be saved" in answer.json()["detail"]


def test_routes_end_to_end(client, db, monkeypatch) -> None:
    intake = importlib.import_module("orchestrator.studio_intake")

    async def _clear(*_args, **_kwargs):
        return {"flags": []}, "gemini/test"

    monkeypatch.setattr(intake, "_call_json", _clear)

    created = client.post(
        "/internal/productions",
        json={
            "title": "Paper Boat",
            "brief": GOOD_BRIEF,
            "project_id": "proj-1",
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    pid = body["production_id"]
    assert body["brief_issues"] == [] and body["target_runtime_s"] == 90
    assert body["brief"]["title"] == "Paper Boat"

    empty = client.post("/internal/productions", json={"title": "Empty"}).json()
    assert empty["brief_issues"] == ["no brief yet"]
    blocked = client.post(
        f"/internal/productions/{empty['production_id']}/lock-brief",
        json={"cost_estimate_usd": 1, "cost_cap_usd": 2},
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["brief_issues"] == ["no brief yet"]

    listed = client.get("/internal/productions?project_id=proj-1").json()
    assert listed["count"] == 1
    assert client.get("/internal/productions/missing").status_code == 404
    assert (
        client.patch("/internal/productions/missing", json={"brief": GOOD_BRIEF}).status_code == 404
    )
    assert (
        client.post(
            "/internal/productions/missing/lock-brief",
            json={"cost_estimate_usd": 1, "cost_cap_usd": 2},
        ).status_code
        == 404
    )

    patched = client.patch(
        f"/internal/productions/{pid}", json={"brief": {**GOOD_BRIEF, "tone": "hopeful"}}
    )
    assert patched.status_code == 200 and patched.json()["brief"]["tone"] == "hopeful"
    assert patched.json()["brief_issues"] == []
    assert (
        client.patch(f"/internal/productions/{pid}", json={"status": "delivered"}).status_code
        == 409
    )

    plan = client.put(f"/internal/productions/{pid}/shot-plan", json={"scenes": _plan()})
    assert plan.status_code == 200 and plan.json()["shot_count"] == 3
    review = client.post(f"/internal/productions/{pid}/rights-review", json={})
    assert review.status_code == 200 and review.json()["clear"] is True
    locked = client.post(
        f"/internal/productions/{pid}/lock-brief",
        json={"cost_estimate_usd": 16, "cost_cap_usd": 40},
    )
    assert locked.status_code == 200, locked.text
    assert locked.json()["status"] == "brief_locked"
    detail = client.get(f"/internal/productions/{pid}").json()
    assert len(detail["scenes"]) == 2 and detail["cost_cap_usd"] == 40.0

    asset = client.post(
        f"/internal/productions/{pid}/assets",
        json={
            "kind": "video",
            "uri": "prod/s1.mp4",
            "shot_id": "s1",
            "cost_usd": 1.2,
        },
    )
    assert asset.status_code == 201
    assert client.get(f"/internal/productions/{pid}/assets?kind=video").json()["assets"]
    take = client.post(
        f"/internal/productions/{pid}/shots/s1/takes",
        json={
            "status": "succeeded",
            "asset_id": asset.json()["asset_id"],
            "cost_usd": 0.5,
        },
    )
    assert take.status_code == 201 and take.json()["take_number"] == 1
    assert client.post(f"/internal/productions/{pid}/shots/zz/takes", json={}).status_code == 404
    takes = client.get(f"/internal/productions/{pid}/shots/s1/takes").json()["takes"]
    assert len(takes) == 1
    selected = client.patch(
        f"/internal/productions/{pid}/takes/{take.json()['take_id']}",
        json={"status": "selected", "score": 0.8},
    )
    assert selected.status_code == 200 and selected.json()["status"] == "selected"
    over = client.post(f"/internal/productions/{pid}/shots/s2/takes", json={"cost_usd": 100})
    assert over.status_code == 409

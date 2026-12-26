"""theStudio build-out PR 12b: storage policy, cleanup, the story bible and recurring references."""

from __future__ import annotations

import asyncio
import importlib
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

rules = importlib.import_module("orchestrator.studio.storage_policy")
bible = importlib.import_module("orchestrator.studio.bible")
brief_mod = importlib.import_module("orchestrator.studio.brief")
edit = importlib.import_module("orchestrator.studio.edit")
mp = importlib.import_module("orchestrator.studio.media_providers")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
storage_takes = importlib.import_module("orchestrator.storage_takes")
storage_shots = importlib.import_module("orchestrator.storage_shots")
studio_storage = importlib.import_module("orchestrator.studio_storage")
gen = importlib.import_module("orchestrator.studio_generation")
render = importlib.import_module("orchestrator.studio_render")
studio_media = importlib.import_module("orchestrator.studio_media")
render_client = importlib.import_module("orchestrator.render_client")
object_store = importlib.import_module("orchestrator.object_store")

from test_studio_productions import GOOD_BRIEF, client, db, pg_dsn  # noqa: F401
from test_studio_shoot import (  # noqa: F401
    BRIEF,
    _locked,
    _plan,
    _Provider,
    _shoot,
    legal_clear,
    storage,
)

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
OLD = (NOW - timedelta(days=30)).isoformat()
NEW = (NOW - timedelta(days=1)).isoformat()


def _asset(asset_id, kind="video", role="clip", shot="s1", created=OLD, uri=None, size=10):
    return {
        "asset_id": asset_id,
        "kind": kind,
        "role": role,
        "shot_id": shot,
        "uri": uri or f"s3://studio/{asset_id}",
        "created_at": created,
        "metadata": {"bytes": size},
    }


# ---------------------------------------------------------------------------
# Policy rules (pure)
# ---------------------------------------------------------------------------


def test_load_policy_and_size_limits() -> None:
    default = rules.load_policy(None)
    assert default.retention_days == 14 and default.limits_bytes["image"] == 25 * rules.MB
    custom = rules.load_policy(
        '{"limits_mb": {"image": 1, "video": -3, "nope": 9}, "retention_days": 0}'
    )
    assert (
        custom.limits_bytes["image"] == rules.MB and custom.limits_bytes["video"] == 512 * rules.MB
    )
    assert custom.retention_days == 0 and "nope" not in custom.limits_bytes
    assert custom.to_dict()["limits_mb"]["image"] == 1
    assert len(custom.problems) == 2 and default.problems == ()
    rules.check_size(custom, "image", rules.MB)
    rules.check_size(custom, "unknown", 10**12)
    with pytest.raises(rules.AssetTooLarge, match="over the 1 MB limit"):
        rules.check_size(custom, "image", rules.MB + 1)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("not json", ["is not valid JSON", '"retention_days": 14']),
        ("[1]", ["is [1]", "must be an object"]),
        ('{"retention_day": 90}', ['"retention_day"', "limits_mb, retention_days"]),
        ('{"retention_days": -1}', ["retention_days is -1", "0 to 36500"]),
        ('{"retention_days": "90"}', ['retention_days is "90"', "whole number"]),
        ('{"retention_days": 0.5}', ["retention_days is 0.5", "whole number"]),
        ('{"retention_days": true}', ["retention_days is true"]),
        ('{"retention_days": null}', ["retention_days is null"]),
        ('{"retention_days": NaN}', ["retention_days is NaN"]),
        ('{"retention_days": 999999999}', ["retention_days is 999999999"]),
        ('{"limits_mb": 5}', ["limits_mb is 5", "must be an object"]),
        ('{"limits_mb": {"vidoe": 9}}', ['unknown kind "vidoe"', "image, video, voice"]),
        ('{"limits_mb": {"video": -3}}', ["limits_mb.video is -3", "above 0"]),
        ('{"limits_mb": {"video": 1e308}}', ["limits_mb.video is 1e+308"]),
        ('{"limits_mb": {"video": "big"}}', ['limits_mb.video is "big"', "above 0"]),
    ],
)
def test_load_policy_names_each_mistake(raw, expected) -> None:
    policy = rules.load_policy(raw)
    assert len(policy.problems) == 1 and policy.retention_days == 14
    assert policy.limits_bytes == rules.StoragePolicy().limits_bytes
    for part in (rules.POLICY_ENV, *expected):
        assert part in policy.problems[0]
    with pytest.raises(rules.PolicyInvalid, match="nothing was deleted"):
        rules.require_valid(policy)


def test_load_policy_accepts_good_settings() -> None:
    good = rules.load_policy('{"limits_mb": {"video": 1.5}, "retention_days": 90.0}')
    assert good.problems == () and good.retention_days == 90
    assert good.to_dict()["problems"] == []
    rules.require_valid(good)
    assert rules.load_policy(" ").problems == ()
    assert len(rules.load_policy('{"retention_days": -1, "limits_mb": {"x": 1}}').problems) == 2
    long = rules.load_policy('{"retention_days": "%s"}' % ("9" * 500)).problems[0]
    assert "..." in long and len(long) < 250


def test_unused_assets_keeps_what_the_cut_needs() -> None:
    assets = [
        _asset("ref", kind="image", role="character_ref", shot=None),
        _asset("board", kind="image", role="storyboard"),
        _asset("used", created="2026-12-01"),
        _asset("loser", created="2026-12-02"),
        _asset("newest", created="2026-12-03"),
        _asset("m-old", kind="master", role="youtube", shot=None, created="2026-12-01"),
        _asset("m-new", kind="master", role="youtube", shot=None, created="2026-12-02"),
        _asset("m-tt", kind="master", role="tiktok", shot=None),
        _asset("v1", kind="voice", role="voice", created="2026-12-01"),
        _asset("v2", kind="voice", role="voice", created="2026-12-02"),
        _asset("thumb", kind="image", role="thumbnail", shot=None),
        _asset("other", kind="image", role="extra"),
        _asset("dry", uri="dryrun://x"),
        _asset("failed", shot="s2", created="2026-12-01"),
        _asset("s2-new", shot="s2", created="2026-12-05"),
    ]
    takes = [
        {"asset_id": "failed", "status": "failed"},
        {"asset_id": "used", "status": "rejected"},
        {"asset_id": "", "status": "failed"},
    ]
    unused = rules.unused_assets(assets, takes, {"s1": "used"})
    assert unused == {
        "loser": "take not used in the cut",
        "m-old": "superseded master",
        "v1": "superseded voice",
        "failed": "failed take",
    }


def test_plan_cleanup_waits_out_retention_and_protects_shared_files() -> None:
    assets = [
        _asset("used", created=NEW),
        _asset("old-loser", created=OLD, size=100),
        _asset("new-loser", created=NEW, size=50),
        _asset("odd-date", created="not a date"),
        _asset("newest", created=(NOW - timedelta(hours=1)).isoformat()),
        _asset("board", kind="image", role="storyboard", uri="s3://studio/shared"),
        _asset(
            "t-old",
            kind="image",
            role="thumbnail",
            shot=None,
            uri="s3://studio/shared",
            created=OLD,
        ),
        _asset("t-new", kind="image", role="thumbnail", shot=None, created=NEW),
    ]
    policy = rules.StoragePolicy()
    live = rules.plan_cleanup({"status": "in_review"}, assets, [], {"s1": "used"}, policy, now=NOW)
    assert [p["asset_id"] for p in live.purge] == ["old-loser", "t-old"]
    assert live.waiting == 2 and live.bytes == 110
    shared = next(p for p in live.purge if p["asset_id"] == "t-old")
    assert shared["delete_object"] is False and shared["reason"] == "superseded image"
    done = rules.plan_cleanup({"status": "delivered"}, assets, [], {"s1": "used"}, policy, now=NOW)
    assert {p["asset_id"] for p in done.purge} == {"old-loser", "new-loser", "odd-date", "t-old"}
    assert done.to_dict()["purge_count"] == 4 and done.waiting == 0
    naive = _asset("naive", created=datetime(2026, 1, 1))  # noqa: DTZ001 - naive input is the case under test
    assert rules._created(naive) == datetime(2026, 1, 1, tzinfo=UTC)
    assert rules.plan_cleanup({"status": "draft"}, [], [], {}, policy).purge == []


def test_build_cut_skips_purged_files() -> None:
    plan = [{"shots": [{"id": "s1", "duration_s": 4, "status": "generated"}]}]
    assets = [
        {
            "asset_id": "a",
            "kind": "video",
            "role": "clip",
            "shot_id": "s1",
            "uri": "purged://a",
            "created_at": OLD,
        }
    ]
    cut = edit.build_cut(plan, assets, selected_assets={"s1": "a"})
    assert cut.items == [] and cut.gaps == ["s1"]


# ---------------------------------------------------------------------------
# Object deletion with versions
# ---------------------------------------------------------------------------


class _NotFound(Exception):
    def __init__(self):
        super().__init__("missing")
        self.response = {"Error": {"Code": "NoSuchKey"}}


_NotFound.__name__ = "ClientError"


class _S3:
    def __init__(self, listed=None, fail=None):
        self.listed = listed or {}
        self.fail = fail
        self.deleted: list = []

    def list_object_versions(self, **kwargs):
        if self.fail:
            raise self.fail
        return self.listed

    def delete_object(self, **kwargs):
        self.deleted.append(kwargs.get("VersionId"))


def _settings(enabled=True):
    return SimpleNamespace(object_storage_enabled=enabled, object_storage_bucket="studio")


def test_delete_object_removes_every_version(monkeypatch) -> None:
    s3 = _S3(
        {
            "Versions": [{"Key": "k", "VersionId": "v1"}, {"Key": "k2", "VersionId": "x"}],
            "DeleteMarkers": [{"Key": "k", "VersionId": "d1"}, {"Key": "k", "VersionId": "null"}],
        }
    )
    monkeypatch.setattr(object_store, "_s3_client", lambda settings: s3)
    assert object_store.delete_object(_settings(), "k") is True
    assert s3.deleted == ["v1", "d1"]
    plain = _S3({})
    monkeypatch.setattr(object_store, "_s3_client", lambda settings: plain)
    assert object_store.delete_object(_settings(), "k") is True and plain.deleted == [None]
    gone = _S3(fail=_NotFound())
    monkeypatch.setattr(object_store, "_s3_client", lambda settings: gone)
    assert object_store.delete_object(_settings(), "k") is True
    broken = _S3(fail=ValueError("auth"))
    monkeypatch.setattr(object_store, "_s3_client", lambda settings: broken)
    with pytest.raises(ValueError):
        object_store.delete_object(_settings(), "k")
    with pytest.raises(RuntimeError, match="disabled"):
        object_store.delete_object(_settings(enabled=False), "k")


# ---------------------------------------------------------------------------
# Size limits where files are stored
# ---------------------------------------------------------------------------


def test_size_limits_on_store_and_render(monkeypatch) -> None:
    monkeypatch.setenv(
        studio_storage.POLICY_ENV, '{"limits_mb": {"image": 0.000001, "master": 0.000001}}'
    )
    big = mp.MediaResult(
        mp.MediaKind.IMAGE, "gemini", "m", "", None, 0.1, content=b"x" * 10, mime_type="image/png"
    )
    with pytest.raises(rules.AssetTooLarge):
        gen.store(None, "p1", big)
    with pytest.raises(render_client.RenderFailed, match="limit"):
        studio_media.put(None, "p1", "master", b"x" * 10, "video/mp4", "mp4")
    monkeypatch.delenv(studio_storage.POLICY_ENV)
    monkeypatch.setattr(
        object_store,
        "put_object",
        lambda settings, key, body, content_type, metadata: {"bucket": "b", "key": key},
    )
    assert studio_media.put(None, "p1", "master", b"x" * 10, "video/mp4", "mp4")["bytes"] == 10
    assert gen.store(None, "p1", big)["bytes"] == 10


# ---------------------------------------------------------------------------
# Cleanup against PostgreSQL
# ---------------------------------------------------------------------------


def test_run_cleanup_previews_then_purges(db, storage, monkeypatch) -> None:
    pid = _locked(db)
    deleted: list[str] = []

    def delete(settings, key):
        if key.endswith("stuck"):
            raise RuntimeError("locked")
        deleted.append(key)
        storage.pop(key, None)
        return True

    monkeypatch.setattr(object_store, "delete_object", delete)
    rows = {}
    for name in ("stuck", "loser", "used"):
        rows[name] = storage_assets.record_asset(
            None,
            pid,
            kind="video",
            uri=f"s3://studio/p/{name}",
            role="clip",
            shot_plan_id="s1",
            metadata={"bytes": 7},
        )
    take = storage_takes.record_take(
        None,
        pid,
        "s1",
        provider="gemini",
        model="veo",
        status="succeeded",
        asset_id=rows["used"]["asset_id"],
    )
    storage_takes.update_take(None, pid, take["take_id"], status="selected")
    preview = asyncio.run(studio_storage.run_cleanup(None, pid))
    assert preview["dry_run"] is True and preview["purge_count"] == 0 and preview["waiting"] == 2
    later = datetime.now(UTC) + timedelta(days=30)
    report = asyncio.run(studio_storage.run_cleanup(None, pid, dry_run=False, now=later))
    assert report["purged"] == [rows["loser"]["asset_id"]]
    assert report["errors"][0]["asset_id"] == rows["stuck"]["asset_id"]
    assert deleted == ["p/loser"]
    clips = {a["asset_id"]: a for a in storage_assets.list_assets(None, pid, kind="video")}
    loser = clips[rows["loser"]["asset_id"]]
    assert loser["uri"].startswith("purged://") and loser["metadata"]["purge_reason"]
    assert clips[rows["used"]["asset_id"]]["uri"] == "s3://studio/p/used"
    assert sp.get_production(None, pid)["metadata"]["storage"]["purge_bytes"] == 14
    assert (
        storage_assets.mark_asset_purged(
            None, pid, rows["loser"]["asset_id"], reason="x", purged_at="now"
        )
        is None
    )
    with pytest.raises(LookupError):
        asyncio.run(studio_storage.run_cleanup(None, "missing"))


def test_cleanup_deletes_nothing_while_the_settings_have_a_mistake(
    client, db, storage, monkeypatch
) -> None:
    pid = _locked(db)
    deleted: list[str] = []
    monkeypatch.setattr(object_store, "delete_object", lambda settings, key: deleted.append(key))
    for name in ("loser", "newest"):
        storage_assets.record_asset(
            None,
            pid,
            kind="video",
            uri=f"s3://studio/p/{name}",
            role="clip",
            shot_plan_id="s1",
        )
    sp.update_production(None, pid, status="cancelled")
    before = storage_assets.list_assets(None, pid)
    monkeypatch.setenv(studio_storage.POLICY_ENV, '{"retention_day": 90}')
    path = f"/internal/productions/{pid}/cleanup"
    preview = client.post(path, json={}).json()
    assert preview["purge_count"] == 1 and '"retention_day"' in preview["policy"]["problems"][0]
    refused = client.post(path, json={"dry_run": False})
    assert refused.status_code == 409
    assert "nothing was deleted" in refused.json()["detail"]
    assert '"retention_day"' in refused.json()["detail"]
    assert deleted == [] and storage_assets.list_assets(None, pid) == before
    shown = client.get("/internal/studio/providers").json()["storage_policy"]
    assert shown["problems"] == preview["policy"]["problems"]
    # Corrected, the same cleanup runs: the refusal also gave the production back.
    monkeypatch.setenv(studio_storage.POLICY_ENV, '{"retention_days": 90}')
    done = client.post(path, json={"dry_run": False})
    assert done.status_code == 200 and deleted == ["p/loser"]


# ---------------------------------------------------------------------------
# Story bible and reference search
# ---------------------------------------------------------------------------


def _ref(asset_id, subject, prompt="", *, production="p1", series="Harbor Tales", uri=None):
    return {
        "asset_id": asset_id,
        "production_id": production,
        "production_title": "Ep",
        "series": series,
        "uri": uri or f"s3://studio/{asset_id}",
        "created_at": "2026-12-01",
        "metadata": {"subject": subject, "prompt": prompt},
    }


def test_search_and_recurring_match() -> None:
    refs = [
        _ref("a", "character:pip", "Character reference sheet of Pip, a folded paper boat"),
        _ref(
            "b", "character:mara", "Character reference sheet of Mara, a girl in a yellow raincoat"
        ),
        _ref("c", "location:workshop", "Establishing reference plate of workshop, no people"),
    ]
    found = bible.search_references("yellow raincoat girl", refs)
    assert [f["asset_id"] for f in found] == ["b"] and found[0]["score"] == 1.0
    assert bible.search_references("paper", refs, kind="location") == []
    assert bible.search_references("the of", refs) == []
    assert [f["asset_id"] for f in bible.search_references("workshop pip", refs, limit=1)] == ["a"]
    assert bible.recurring_match("character:pip", "", refs)["asset_id"] == "a"
    assert bible.recurring_match("character:pippa", "girl yellow raincoat", refs)["asset_id"] == "b"
    assert bible.recurring_match("character:gull", "a grey gull", refs) is None
    assert bible.recurring_match("character:gull", "", refs) is None


def test_build_bible() -> None:
    brief = brief_mod.normalize_brief(
        {"title": "Paper Boat", **BRIEF, "series": "  Harbor   Tales "}
    )[0]
    assert brief.series == "Harbor Tales"
    refs = [
        _ref("a", "character:pip"),
        _ref("x", "character:mara", uri="purged://x"),
        {
            **_ref("c", "location:workshop"),
            "metadata": {"subject": "location:workshop", "reused_from": {"production_id": "p0"}},
        },
    ]
    result = bible.build_bible(brief, refs, plan=[{"chapter": "One"}, {"chapter": "One"}, {}])
    assert result["series"] == "Harbor Tales" and result["chapters"] == ["One"]
    pip = result["characters"][0]
    assert pip["subject"] == "character:pip" and pip["reference_asset_ids"] == ["a"]
    assert result["locations"][1]["from_production"] == "p0"
    assert result["missing_references"] == ["character:mara", "location:flooded-street"]
    assert result["look"]


# ---------------------------------------------------------------------------
# Recurring characters across a series
# ---------------------------------------------------------------------------


def _series(series: str, **brief) -> str:
    pid = sp.create_production(
        None, title="Paper Boat", brief={**BRIEF, "series": series, **brief}
    )["production_id"]
    sp.lock_production_brief(None, pid, cost_estimate_usd=10, cost_cap_usd=40)
    storage_shots.replace_shot_plan(None, pid, _plan())
    return pid


def test_series_episodes_reuse_references(db, storage, legal_clear, monkeypatch) -> None:
    monkeypatch.delenv("STUDIO_MONTHLY_CAP_USD", raising=False)
    first = _series("Harbor Tales")
    report = _shoot(first, _Provider())
    assert report["references_made"] == 4 and report["references_reused"] == 0
    second = _series("harbor tales")
    provider = _Provider()
    again = _shoot(second, provider)
    assert again["references_reused"] == 4 and again["references_made"] == 0, again
    images = [r for r in provider.requests if r.kind is mp.MediaKind.IMAGE]
    assert images == []
    refs = [
        a
        for a in storage_assets.list_assets(None, second, kind="image")
        if a["role"].endswith("_ref")
    ]
    assert all(a["metadata"]["reused_from"]["production_id"] == first for a in refs)
    assert all(float(a["cost_usd"] or 0) == 0 for a in refs)
    other = _locked(db)
    alone = _shoot(other, _Provider())
    assert alone["references_reused"] == 0 and alone["references_made"] == 4


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


def test_storage_bible_and_reference_routes(client, db, storage, legal_clear, monkeypatch) -> None:
    monkeypatch.delenv("STUDIO_MONTHLY_CAP_USD", raising=False)
    monkeypatch.setattr(object_store, "delete_object", lambda settings, key: True)
    pid = _series("Harbor Tales")
    _shoot(pid, _Provider())
    preview = client.post(f"/internal/productions/{pid}/cleanup", json={})
    assert preview.status_code == 200 and preview.json()["dry_run"] is True
    assert client.post("/internal/productions/missing/cleanup", json={}).status_code == 404

    async def broken(*args, **kwargs):
        raise RuntimeError("storage off")

    monkeypatch.setattr(studio_storage, "run_cleanup", broken)
    assert (
        client.post(f"/internal/productions/{pid}/cleanup", json={"dry_run": False}).status_code
        == 503
    )
    book = client.get(f"/internal/productions/{pid}/bible").json()
    assert book["series"] == "Harbor Tales" and book["missing_references"] == []
    assert len(book["characters"][0]["reference_asset_ids"]) == 1
    assert client.get("/internal/productions/missing/bible").status_code == 404
    hits = client.get("/internal/studio/references", params={"q": "paper boat"}).json()
    assert hits["results"][0]["subject"] == "character:pip"
    newest = client.get(
        "/internal/studio/references", params={"series": "Harbor Tales", "kind": "location"}
    ).json()
    assert {r["subject"] for r in newest["results"]} == {
        "location:flooded-street",
        "location:workshop",
    }
    assert newest["results"][0]["score"] is None
    assert client.get("/internal/studio/references", params={"kind": "bad"}).status_code == 422

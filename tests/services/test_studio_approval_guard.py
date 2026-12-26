"""The general edit routes cannot stand in for an approval, a hold or a rights result."""

from __future__ import annotations

import ast
import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

from test_studio_productions import GOOD_BRIEF, client, db, pg_dsn  # noqa: F401

sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
pr = importlib.import_module("orchestrator.studio.production_records")

CHECKED_MASTER = {
    "provenance": {
        "manifest_sha256": "0" * 64,
        "ai_generated": True,
        "disclosure": {"label": "AI-generated content"},
        "ingredients": [],
    },
    "measurements": {"tags": {"ai_generated": "true"}},
}


def _in_review(*, master: bool = True) -> str:
    pid = sp.create_production(None, title="Paper Boat", brief=dict(GOOD_BRIEF))["production_id"]
    sp.lock_production_brief(None, pid, cost_estimate_usd=5, cost_cap_usd=20)
    sp.update_production(None, pid, status="in_production")
    if master:
        storage_assets.record_asset(
            None,
            pid,
            kind="master",
            uri="s3://studio/m.mp4",
            role="tiktok",
            metadata=CHECKED_MASTER,
        )
    sp.update_production(None, pid, status="in_review")
    return pid


def test_an_edit_cannot_deliver_and_changes_nothing(client, db) -> None:
    pid = _in_review()
    before = sp.get_production(None, pid)
    for body in (
        {"status": "delivered"},
        {
            "status": "delivered",
            "title": "New",
            "metadata": {"reviews": [{"decision": "approve"}]},
        },
    ):
        refused = client.patch(f"/internal/productions/{pid}", json=body)
        assert refused.status_code == 409
        assert "approving its cut" in refused.json()["detail"]
    assert sp.get_production(None, pid) == before


def test_a_normal_approval_still_delivers(client, db) -> None:
    pid = _in_review()
    done = client.post(f"/internal/productions/{pid}/review", json={"decision": "approve"})
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "delivered"
    assert done.json()["metadata"]["reviews"][-1]["decision"] == "approve"


def test_an_edit_cannot_put_a_production_in_review(client, db) -> None:
    pid = _in_review()
    sp.update_production(None, pid, status="in_production")
    refused = client.patch(f"/internal/productions/{pid}", json={"status": "in_review"})
    assert refused.status_code == 409 and "render it" in refused.json()["detail"]
    assert sp.get_production(None, pid)["status"] == "in_production"


@pytest.mark.parametrize("key", sorted(pr.RESERVED_METADATA_KEYS))
def test_an_edit_cannot_write_the_studios_records(client, db, key) -> None:
    pid = _in_review(master=False)
    before = sp.get_production(None, pid)
    refused = client.patch(
        f"/internal/productions/{pid}", json={"metadata": {"note": "x", key: None}}
    )
    assert refused.status_code == 409 and key in refused.json()["detail"]
    assert sp.get_production(None, pid) == before
    created = client.post("/internal/productions", json={"title": "x", "metadata": {key: {}}})
    assert created.status_code == 409
    assert len(sp.list_productions(None)) == 1


def test_a_cost_hold_cannot_be_edited_away(client, db) -> None:
    pid = sp.create_production(None, title="Paper Boat", brief=dict(GOOD_BRIEF))["production_id"]
    sp.lock_production_brief(None, pid, cost_estimate_usd=5, cost_cap_usd=20)
    sp.record_script_outcome(None, pid, estimate_usd=30, metadata={}, hold={"estimate_usd": 30})
    path = f"/internal/productions/{pid}"
    assert client.patch(path, json={"metadata": {"cost_hold": None}}).status_code == 409
    held = client.patch(path, json={"status": "in_production"})
    assert held.status_code == 409 and "approve it" in held.json()["detail"]
    assert sp.get_production(None, pid)["status"] == "brief_locked"


def test_an_added_asset_cannot_pass_for_a_checked_one(client, db) -> None:
    pid = _in_review(master=False)
    path = f"/internal/productions/{pid}/assets"
    master = {"kind": "master", "uri": "s3://studio/m.mp4", "metadata": CHECKED_MASTER}
    assert client.post(path, json=master).status_code == 409
    reviewed = {
        "kind": "image",
        "uri": "s3://studio/r.png",
        "metadata": {"art_review": {"verdict": "approved"}},
    }
    refused = client.post(path, json=reviewed)
    assert refused.status_code == 409 and "art_review" in refused.json()["detail"]
    assert storage_assets.list_assets(None, pid) == []


def test_own_fields_and_free_metadata_still_edit(client, db) -> None:
    pid = _in_review(master=False)
    edited = client.patch(
        f"/internal/productions/{pid}",
        json={"title": "Paper Boat II", "metadata": {"compare_models": "all", "note": "x"}},
    )
    assert edited.status_code == 200 and edited.json()["title"] == "Paper Boat II"
    assert edited.json()["metadata"]["compare_models"] == "all"


def test_storage_refuses_delivery_without_the_approving_review(db) -> None:
    pid = _in_review()
    for metadata in (None, {"reviews": []}, {"reviews": [{"decision": "changes"}]}):
        with pytest.raises(pr.ProductionError, match="approving its cut"):
            sp.update_production(None, pid, status="delivered", metadata=metadata)
    assert sp.get_production(None, pid)["status"] == "in_review"


def test_every_record_the_studio_writes_is_reserved() -> None:
    """A step that stores a new kind of record must also protect it from plain edits."""
    written: set[str] = set()
    for path in (ROOT / "services" / "orchestrator" / "orchestrator").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call) or not any(
                isinstance(n, ast.Attribute) and n.attr == "update_production"
                for n in (node.func, *node.args)
            ):
                continue
            for keyword in node.keywords:
                if keyword.arg == "metadata" and isinstance(keyword.value, ast.Dict):
                    written |= {k.value for k in keyword.value.keys if isinstance(k, ast.Constant)}
    assert {"reviews", "act_reviews", "rights_review", "render"} <= written
    assert written <= pr.RESERVED_METADATA_KEYS

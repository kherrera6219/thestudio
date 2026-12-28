"""Studio workload: which roles work on which productions, and what waits on you."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

workload = importlib.import_module("orchestrator.studio.workload")
roster = importlib.import_module("orchestrator.studio.roster")


def _production(
    production_id: str,
    status: str,
    *,
    run_status: str | None = None,
    updated_at: str = "2026-12-20T10:00:00+00:00",
    title: str = "",
) -> dict:
    metadata: dict = {}
    if run_status is not None:
        metadata["pipeline"] = {"status": run_status}
    return {
        "production_id": production_id,
        "title": title or production_id,
        "status": status,
        "metadata": metadata,
        "updated_at": updated_at,
    }


def _ids_for(work: dict[str, list[str]], short_code: str) -> list[str]:
    agent = next(a for a in roster.STUDIO_ROSTER if a.short_code == short_code)
    return work[agent.agent_id]


def test_run_status_reads_the_pipeline_outcome() -> None:
    assert workload.run_status(_production("p", "in_production", run_status="shoot_partial")) == (
        "shoot_partial"
    )
    assert workload.run_status({"metadata": None}) == ""
    assert workload.run_status({"metadata": {"pipeline": "bad"}}) == ""
    assert workload.run_status({}) == ""


def test_waiting_reason() -> None:
    assert workload.waiting_reason(_production("p", "draft")) is None
    assert workload.waiting_reason(_production("p", "in_production")) is None
    for status in (
        "needs_decision",
        "shoot_needs_decision",
        "shoot_stopped_at_cap",
        "shoot_partial",
    ):
        assert (
            workload.waiting_reason(_production("p", "in_production", run_status=status))
            == "decision"
        )
    assert workload.waiting_reason(_production("p", "in_review")) == "screening"
    assert workload.waiting_reason(_production("p", "delivered")) is None
    assert workload.waiting_reason(_production("p", "cancelled")) is None


def test_work_by_role_shows_only_what_is_running() -> None:
    work = workload.work_by_role({"DP": {"shoot-2", "shoot-1"}, "LEGAL": {"shoot-1"}}, progress=99)
    assert set(work) == set(roster.STUDIO_ROSTER_BY_ID)
    assert _ids_for(work, "DP") == ["shoot-1", "shoot-2"]
    assert _ids_for(work, "LEGAL") == ["shoot-1"]
    assert _ids_for(work, "EDITOR") == []
    assert all(ids == [] for ids in workload.work_by_role({}).values())


def test_work_by_role_skips_roles_not_online_yet() -> None:
    active = {"VFX": {"shoot-1"}}
    assert all(ids == [] for ids in workload.work_by_role(active, progress=0).values())
    assert _ids_for(workload.work_by_role(active, progress=99), "VFX") == ["shoot-1"]
    assert _ids_for(workload.work_by_role(active), "VFX") == ["shoot-1"]


def test_backlog_counts_and_waiting_list() -> None:
    summary = workload.backlog(
        [
            _production("a", "draft"),
            _production(
                "b",
                "in_production",
                run_status="needs_decision",
                updated_at="2026-12-20T09:00:00+00:00",
                title="Bee",
            ),
            _production("c", "in_review", updated_at="2026-12-20T08:00:00+00:00"),
            _production("d", "delivered"),
            _production("e", "unknown"),
        ],
        counts={"draft": 1, "in_production": 1, "in_review": 1, "delivered": 1, "unknown": 1},
    )
    assert summary["status_counts"] == {
        "draft": 1,
        "brief_locked": 0,
        "in_production": 1,
        "in_review": 1,
        "delivered": 1,
        "cancelled": 0,
    }
    assert summary["active"] == 3
    assert [item["production_id"] for item in summary["waiting_on_you"]] == ["c", "b"]
    assert summary["waiting_on_you"][1] == {
        "production_id": "b",
        "title": "Bee",
        "reason": "decision",
        "since": "2026-12-20T09:00:00+00:00",
    }


def test_activity_events_are_newest_first_and_limited() -> None:
    events = workload.activity_events(
        [
            _production("old", "draft", updated_at="2026-12-20T08:00:00+00:00"),
            _production(
                "new",
                "in_production",
                run_status="shoot_partial",
                updated_at="2026-12-20T09:00:00+00:00",
            ),
            {"status": "draft"},
        ],
        limit=5,
    )
    assert [event["production_id"] for event in events] == ["new", "old"]
    assert events[0]["event_type"] == "PRODUCTION_IN_PRODUCTION"
    assert events[0]["new_state"] == "IN_PRODUCTION"
    assert events[0]["previous_state"] is None
    assert events[0]["run_status"] == "shoot_partial"
    assert events[1]["run_status"] is None
    assert workload.activity_events([_production("x", "draft")], limit=0) == []

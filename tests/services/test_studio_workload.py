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


def test_every_role_code_in_the_stage_map_is_on_the_roster() -> None:
    codes = {agent.short_code for agent in roster.STUDIO_ROSTER}
    for status, roles in workload.ROLES_BY_STATUS.items():
        assert roles <= codes, (status, sorted(roles - codes))
    assert set(workload.ROLES_BY_STATUS) == set(workload.ACTIVE_STATUSES)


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


def test_work_by_role_follows_the_stage() -> None:
    work = workload.work_by_role(
        [
            _production("draft-1", "draft"),
            _production("shoot-1", "in_production"),
            _production("done-1", "delivered"),
        ],
        progress=99,
    )
    assert set(work) == set(roster.STUDIO_ROSTER_BY_ID)
    assert _ids_for(work, "PRODUCER") == ["draft-1"]
    assert _ids_for(work, "LEGAL") == ["draft-1", "shoot-1"]
    assert _ids_for(work, "DP") == ["shoot-1"]
    assert _ids_for(work, "EDITOR") == []
    assert all("done-1" not in ids for ids in work.values())


def test_work_by_role_skips_roles_not_online_yet() -> None:
    productions = [_production("shoot-1", "in_production")]
    early = workload.work_by_role(productions, progress=0)
    assert all(ids == [] for ids in early.values())
    late = workload.work_by_role(productions, progress=99)
    assert _ids_for(late, "VFX") == ["shoot-1"]
    default = workload.work_by_role(productions)
    vfx = next(a for a in roster.STUDIO_ROSTER if a.short_code == "VFX")
    assert default[vfx.agent_id] == (["shoot-1"] if roster.is_online(vfx.agent_id) else [])


def test_work_by_role_ignores_productions_waiting_on_the_operator() -> None:
    work = workload.work_by_role(
        [
            _production("stopped", "in_production", run_status="shoot_stopped_at_cap"),
            _production("screening", "in_review"),
            {"status": "draft"},
        ],
        progress=99,
    )
    assert all(ids == [] for ids in work.values())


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
        ]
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

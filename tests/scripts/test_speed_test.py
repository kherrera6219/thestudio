"""What the speed test calls a failure (``scripts/speed_test.py``). The run itself is in CI."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

speed_test = pytest.importorskip("speed_test")


def _part(read: tuple[float, float] = (30, 100), write: tuple[float, float] = (15, 60), **more):
    return {
        "users": 20,
        "errors": 0,
        "problems": [],
        "read": {"p50": read[0], "p95": read[1]},
        "write": {"p50": write[0], "p95": write[1]},
        **more,
    }


@pytest.mark.parametrize(
    ("found", "problem"),
    [
        (_part(), None),
        (_part(errors=1, problems=["GET /x: HTTP 502"]), "HTTP 502"),
        (_part(read=(30, 251)), "95% of the reads"),
        (_part(write=(15, 501)), "95% of the writes"),
        # More people may wait longer, in proportion.
        (_part(read=(30, 700), users=60), None),
        (_part(read=(30, 800), users=60), "95% of the reads"),
        # Twice the usual time is a miss, a few milliseconds are not.
        (_part(read=(70, 200)), "the usual read"),
        (_part(read=(50, 200), write=(35, 60)), None),
    ],
)
def test_a_part_misses(found: dict[str, Any], problem: str | None) -> None:
    wrong = speed_test.misses(found, _part(), 1.0)
    assert [problem in one for one in wrong] == ([True] if problem else [])


def test_a_slower_machine_gets_more_time_but_not_past_the_targets() -> None:
    assert speed_test.misses(_part(read=(70, 200)), _part(), 1.5) == []
    assert speed_test.misses(_part(read=(70, 260)), _part(), 1.5)


def test_one_more_question_to_the_database_fails_on_any_machine() -> None:
    was = {"library": {"statements": 6, "bytes": 15_000}}
    assert speed_test.more_work({"library": {"statements": 6, "bytes": 20_000}}, was) == []
    assert speed_test.more_work({"library": {"statements": 5, "bytes": 1}}, was) == []
    assert len(speed_test.more_work({"library": {"statements": 7, "bytes": 90_000}}, was)) == 2


def test_the_stored_baseline_meets_the_targets_and_covers_every_part() -> None:
    known = json.loads(speed_test.BASELINE.read_text())
    assert set(known["parts"]) == set(speed_test.SCENARIOS)
    for part in known["parts"].values():
        assert part["users"] == 20
        assert part["read"]["p95"] <= speed_test.READ_P95_MS
        assert part["write"]["p95"] <= speed_test.WRITE_P95_MS


def test_every_change_is_measured_and_every_night_with_more_people() -> None:
    flow = yaml.safe_load((ROOT / ".github/workflows/speed.yml").read_text())
    assert {"pull_request", "schedule"} <= set(flow[True])
    steps = {step["name"]: step for step in flow["jobs"]["speed"]["steps"]}
    assert "'schedule' && '60'" in steps["Measure"]["env"]["USERS"]
    assert "speed_test.py" in steps["Measure"]["run"]
    assert steps["Upload the results"]["if"] == "always()"

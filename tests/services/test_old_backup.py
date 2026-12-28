"""A backup from version 2.4.0 opens in this one, and nothing uses the old project's tables.

``fixtures/backups/studio-2.4.0.json`` was made with the code and the schema of 2.4.0 (commit
c9bfe0d, migrations up to V021): one production with two shots, a clip, a take and a cost of
$1.50. It holds the old project's tables too; they are empty, as on every PC.
"""

from __future__ import annotations

import importlib
import json
import re
from pathlib import Path

import test_studio_backup as current
from test_activity_log import fresh  # noqa: F401
from test_studio_backup import SETTINGS, studio  # noqa: F401
from test_studio_productions import _make, db, pg_dsn  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "services" / "orchestrator" / "orchestrator"
OLD_BACKUP = ROOT / "tests" / "fixtures" / "backups" / "studio-2.4.0.json"

shots = importlib.import_module("orchestrator.storage_shots")
takes = importlib.import_module("orchestrator.storage_takes")
assets = importlib.import_module("orchestrator.storage_assets")
backup, sp = current.backup, current.sp

# Tables of the old project. They stay for now: older backups name them, and dropping them
# needs a migration that also changes prune_audit_tables() and two foreign keys.
OLD_TABLES = {
    "missions",
    "mission_audit_reports",
    "mission_build_artifacts",
    "mission_knowledge",
    "mission_logicnodes",
    "mission_pod_assignments",
    "mission_runtime_qc",
    "mission_state_events",
    "mission_testdata_manifests",
    "project_accepted_versions",
    "project_decisions",
    "project_handoff",
    "project_work_items",
    "projects",
    "review_approvals",
}


def _unpack(folder: Path) -> str:
    saved = json.loads(OLD_BACKUP.read_text(encoding="utf-8"))
    for name, text in saved["files"].items():
        path = folder / saved["name"] / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    return saved["name"]


def test_a_backup_of_2_4_0_restores_and_works(fresh, studio, db, pg_dsn) -> None:
    psycopg = importlib.import_module("psycopg")
    scripts = sorted((ORCHESTRATOR / "migrations").glob("V*.sql"))
    newest = scripts[-1].name[1:4]
    with psycopg.connect(pg_dsn, autocommit=True) as conn:
        # The other tests' database has only the studio's tables. That they pass shows that
        # nothing needs the old ones; a real database, like this one, has them all.
        for script in scripts:
            conn.execute(script.read_text(encoding="utf-8"))
        conn.execute("UPDATE schema_migrations SET version = %s", (newest,))
    _make(db, title="Made after the backup")
    studio.media.clear()
    name = _unpack(studio.folder)

    listed = backup.list_backups()[0]
    assert (listed["name"], listed["productions"], listed["media_files"]) == (name, 1, 1)
    assert backup.restore_backup(SETTINGS, name)["media_added"] == 1

    (production,) = sp.list_productions(None, limit=10)
    pid = production["production_id"]
    assert (production["title"], production["cost_actual_usd"]) == ("Paper Boat", 1.5)
    assert studio.media == {"studio/clip.mp4": b"clip one"}
    (scene,) = shots.get_shot_plan(None, pid)
    assert [shot["description"] for shot in scene["shots"]] == [
        "Pip is set on the water",
        "Pip drifts past lamps",
    ]
    (clip,) = assets.list_assets(None, pid)
    (take,) = takes.list_takes(None, pid, "s1")
    assert take["asset_id"] == clip["asset_id"]
    with psycopg.connect(pg_dsn) as conn:
        spent = conn.execute(
            "SELECT production_title, actual_usd FROM studio_spend_reservations"
        ).fetchall()
        assert [(title, float(usd)) for title, usd in spent] == [("Paper Boat", 1.5)]

    # And work goes on in it, up to the next backup.
    sp.update_production(None, pid, title="Paper Boat II")
    takes.record_take(None, pid, "s2", asset_id=clip["asset_id"])
    _make(db, title="The next one")
    again = backup.create_backup(SETTINGS)
    assert (again["productions"], again["media_files"]) == (2, 1)
    backup.restore_backup(SETTINGS, again["name"])
    assert {p["title"] for p in sp.list_productions(None, limit=10)} == {
        "Paper Boat II",
        "The next one",
    }


def test_no_code_uses_the_old_tables() -> None:
    found = set()
    for path in ORCHESTRATOR.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for table in OLD_TABLES:
            if re.search(rf"\b(?:FROM|INTO|UPDATE|JOIN|TABLE)\s+{table}\b|\"{table}\"", text):
                found.add((path.name, table))
    # Their rights: the studio's account may not change old audit rows.
    assert found == {
        ("database_access.py", "mission_audit_reports"),
        ("database_access.py", "mission_state_events"),
    }

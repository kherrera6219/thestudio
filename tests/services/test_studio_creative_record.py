"""The record of what a person decided about a film."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

creative_record = importlib.import_module("orchestrator.studio.creative_record")

from test_studio_productions import GOOD_BRIEF, client, db, pg_dsn  # noqa: F401


def test_the_record_lists_a_persons_choices_in_order() -> None:
    record = creative_record.build_record(
        {
            "title": "Paper Boat",
            "brief": {"logline": "A boat sails home", "tone": ""},
            "brief_locked_at": "2026-12-02T10:00:00+00:00",
            "metadata": {
                "rights_override": {"note": "Pip is ours", "by": "operator"},
                "producer": {
                    "chat": [
                        {"role": "user", "content": "A boat\nfinds home", "at": "2026-12-01T09:00"},
                        {"role": "producer", "content": "Which tone?", "at": "2026-12-01T09:00"},
                    ]
                },
                "reviews": [
                    {"decision": "approve", "notes": "", "at": "2026-12-05T09:00"},
                    {"decision": "changes", "notes": "Darker sky", "at": "2026-12-03T09:00"},
                ],
                "act_reviews": [{"decision": "approve", "act": 1, "at": "2026-12-04T10:00"}],
                "agreed_changes": [{"at": "2026-12-04T09:00", "changes": ["Shot s1: darker"]}],
            },
        },
        [{"shots": [{"id": "s1"}, {"id": "s2", "metadata": {"left_out": True}}]}],
    )
    assert [e["what"] for e in record["entries"]] == [
        "Told the Producer",
        "Approved the brief and its budget",
        "Asked for changes to the cut",
        "Chose these changes from the studio's plan",
        "Approved act 1",
        "Approved the finished cut",
    ]
    assert record["left_out_shots"] == ["s2"]
    text = record["text"]
    assert "Which tone?" not in text  # only the person's words
    assert (
        "    A boat\n    finds home" in text and "Signed off the rights check: Pip is ours" in text
    )
    assert "Logline: A boat sails home" in text and "Tone:" not in text
    assert "SHOTS LEFT OUT OF THE FILM: s2" in text


def test_the_record_of_an_empty_production() -> None:
    record = creative_record.build_record({"title": "", "metadata": None, "brief": None})
    assert record["entries"] == [] and "None yet." in record["text"]


def test_creative_record_route(db, client) -> None:
    sp = importlib.import_module("orchestrator.storage_productions")
    pid = sp.create_production(None, title="Paper Boat", tier="short", brief=GOOD_BRIEF)[
        "production_id"
    ]
    body = client.get(f"/internal/productions/{pid}/creative-record").json()
    assert body["title"] == "Paper Boat" and body["text"].startswith("Creative record: Paper Boat")
    assert client.get("/internal/productions/nope/creative-record").status_code == 404

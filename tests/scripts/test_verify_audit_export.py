"""scripts/verify_audit_export.py: a changed activity log export must not pass."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import verify_audit_export

from shared_runtime import audit_chain


@pytest.fixture
def exported(tmp_path) -> Path:
    entries, prev = [], audit_chain.GENESIS
    for seq in (1, 2):
        entry = {
            "seq": seq,
            "at": "2026-12-26T10:00:00.000000+00:00",
            "actor": "console key",
            "key_id": "1a2b3c4d5e6f",
            "action": "brief_locked",
            "production_id": "film",
            "detail": {"cap_usd": 6},
            "prev_hash": prev,
        }
        prev = entry["hash"] = audit_chain.entry_hash(entry)
        entries.append(entry)
    file = tmp_path / "log.jsonl"
    file.write_bytes(audit_chain.export("secret", entries, exported_at="2026-12-26"))
    return file


def test_a_whole_export_passes(exported, capsys) -> None:
    seal = audit_chain.seal_id(audit_chain.public_key("secret"))
    assert verify_audit_export.main([str(exported), "--seal", seal]) == 0
    assert "VERIFIED: 2 entries" in capsys.readouterr().out
    assert verify_audit_export.main([str(exported)]) == 0
    assert "Compare the seal" in capsys.readouterr().out


def test_a_changed_export_fails(exported, capsys) -> None:
    assert verify_audit_export.main([str(exported), "--seal", "0000-0000-0000-0000"]) == 1
    exported.write_bytes(exported.read_bytes().replace(b'"cap_usd":6', b'"cap_usd":5', 1))
    assert verify_audit_export.main([str(exported)]) == 1
    out = capsys.readouterr().out
    assert "NOT VERIFIED" in out and "entry 1 was changed" in out
    assert verify_audit_export.main([str(exported.with_name("gone"))]) == 2

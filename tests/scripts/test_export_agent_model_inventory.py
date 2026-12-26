import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "scripts" / "export_agent_model_inventory.py"

spec = importlib.util.spec_from_file_location("export_agent_model_inventory", MODULE_PATH)
assert spec is not None and spec.loader is not None
inventory = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = inventory
spec.loader.exec_module(inventory)


def test_build_inventory_classifies_preview_and_stable_routes(monkeypatch) -> None:
    monkeypatch.setattr(
        inventory,
        "build_agent_integrations_snapshot",
        lambda: {
            "agents": [
                {
                    "agent_id": "AGENT-01-PM",
                    "llm_recommendation": {
                        "provider": "openai",
                        "model": "gpt-5.5",
                    },
                },
                {
                    "agent_id": "AGENT-30-PODD-MGR",
                    "llm_recommendation": {
                        "provider": "some-vendor",
                        "model": "some-vendor-next-9.0-preview",
                        "fallback_provider": "openai",
                        "fallback_model": "gpt-5.5",
                    },
                },
            ]
        },
    )

    payload = inventory.build_inventory()
    assert payload["summary"]["total_agents"] == 2
    assert payload["summary"]["blocked_agent_count"] == 1
    assert payload["summary"]["lifecycle_counts"]["preview"] == 1


def test_script_finds_its_own_modules(tmp_path) -> None:
    """The release job runs it as a plain command, with no PYTHONPATH."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    output = tmp_path / "inventory.json"
    subprocess.run(
        [sys.executable, str(MODULE_PATH), "--output-file", str(output)],
        cwd=tmp_path,
        env=env,
        check=True,
        timeout=120,
    )
    assert json.loads(output.read_text(encoding="utf-8"))["summary"]["total_agents"] > 0

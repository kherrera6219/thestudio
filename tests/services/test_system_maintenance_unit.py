import json
from types import SimpleNamespace

from orchestrator.system_maintenance import diagnostic_report


def test_diagnostic_report_leaves_out_secrets_and_connection_passwords(monkeypatch) -> None:
    # What is a secret is written in the settings catalog; a name that is not there is left
    # out as well, because nobody knows what it holds.
    monkeypatch.setenv(
        "POSTGRES_URL", "postgresql://postgres:CHANGE_ME_super_secret@postgres:5432/factory"
    )
    monkeypatch.setenv("REDIS_URL", "redis://:CHANGE_ME_redis_secret@redis:6379/0")
    monkeypatch.setenv("VAULT_TOKEN", "hvs.super-secret-vault-token")
    monkeypatch.setenv("VAULT_ROLE_ID", "role-id-12345")
    monkeypatch.setenv("SOMEBODY_ELSES_SETTING", "who-knows")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("STUDIO_COMPARE_TAKES", "sometimes")
    monkeypatch.setenv("GEMINI_API_KEY", "a-key-of-a-person")

    report = diagnostic_report(SimpleNamespace())

    settings = report["settings"]
    assert "VAULT_TOKEN" not in settings
    assert "VAULT_ROLE_ID" not in settings
    assert "SOMEBODY_ELSES_SETTING" not in settings and "GEMINI_API_KEY" not in settings
    assert settings["LLM_PROVIDER"] == "gemini"
    assert any("STUDIO_COMPARE_TAKES" in line for line in report["settings_problems"])
    assert settings["POSTGRES_URL"].startswith("postgresql://postgres:***@")
    text = json.dumps(report)
    assert "CHANGE_ME_" not in text and "a-key-of-a-person" not in text
    assert report["name"].startswith("studio-diagnostics-")
    assert "table_counts" in report["database"]

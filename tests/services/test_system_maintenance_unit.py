import json
from types import SimpleNamespace

from orchestrator.system_maintenance import diagnostic_report


def test_diagnostic_report_leaves_out_secrets_and_connection_passwords(monkeypatch) -> None:
    # Regression: the env sanitizer only excluded var names containing
    # _KEY/_SECRET/_PASSWORD -- real vars like POSTGRES_URL/REDIS_URL embed
    # a plaintext password in the connection string's userinfo segment
    # despite carrying none of those name markers, and VAULT_TOKEN/
    # VAULT_ROLE_ID carried no matching substring at all.
    monkeypatch.setenv(
        "POSTGRES_URL", "postgresql://postgres:CHANGE_ME_super_secret@postgres:5432/factory"
    )
    monkeypatch.setenv("REDIS_URL", "redis://:CHANGE_ME_redis_secret@redis:6379/0")
    monkeypatch.setenv("VAULT_TOKEN", "hvs.super-secret-vault-token")
    monkeypatch.setenv("VAULT_ROLE_ID", "role-id-12345")
    monkeypatch.setenv("SOME_OTHER_SETTING", "harmless-value")

    report = diagnostic_report(SimpleNamespace())

    settings = report["settings"]
    assert "VAULT_TOKEN" not in settings
    assert "VAULT_ROLE_ID" not in settings
    assert settings["SOME_OTHER_SETTING"] == "harmless-value"
    assert settings["POSTGRES_URL"].startswith("postgresql://postgres:***@")
    text = json.dumps(report)
    assert "CHANGE_ME_" not in text
    assert report["name"].startswith("studio-diagnostics-")
    assert "table_counts" in report["database"]

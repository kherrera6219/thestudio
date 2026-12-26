import json
from types import SimpleNamespace

from orchestrator import system_maintenance
from orchestrator.system_maintenance import diagnostic_report

# One of everything that must never be in a report that someone else reads. Each is planted
# in a place where a person can put it.
PLANTED = {
    "POSTGRES_URL": "postgresql://postgres:CHANGE_ME_super_secret@postgres:5432/factory",
    "REDIS_URL": "redis://:CHANGE_ME_redis_secret@redis:6379/0",
    "GEMINI_API_KEY": "a-key-of-a-person",
    "VAULT_TOKEN": "hvs.super-secret-vault-token",
    "SOMEBODY_ELSES_SETTING": "who-knows",
    # Free text, and values in the wrong place.
    "STUDIO_OUTPUT_HOST_ROOT": r"C:\Users\Marisol Vantongeren\AppData\output",
    "OPENAI_BASE_URL": "https://marisol@studio-lantern.example/v1",
    "GEMINI_MODEL": "The Lantern Keeper",
    "STUDIO_COMPARE_TAKES": "a-key-pasted-here",
    "STUDIO_RATES_JSON": "INT. LIGHTHOUSE - NIGHT",
    "STUDIO_LANTERN_KEEPER_SCRIPT": "1",
}
PRIVATE = (
    "super_secret", "redis_secret", "a-key-of-a-person", "hvs.", "who-knows", "marisol",
    "vantongeren", "lantern", "a-key-pasted", "lighthouse",
)  # fmt: skip


def test_a_report_for_someone_else_holds_nothing_private(monkeypatch) -> None:
    for name, value in PLANTED.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("STUDIO_TRASH_DAYS", "12")
    monkeypatch.setenv("STUDIO_COLOR_MATCH", "no")
    providers = {"gemini": {"call_count": 3, "models": {"The Lantern Keeper": 3}}}
    monkeypatch.setattr(
        system_maintenance, "get_provider_health_summary", lambda: {"providers": providers}
    )

    report = diagnostic_report(SimpleNamespace())

    text = json.dumps(report)
    found = [word for word in PRIVATE if word in text.lower()]
    assert not found

    settings = report["settings"]
    assert settings["LLM_PROVIDER"] == "openai"
    assert settings["STUDIO_TRASH_DAYS"] == "12" and settings["STUDIO_COLOR_MATCH"] == "off"
    assert (
        settings["GEMINI_API_KEY"] == settings["POSTGRES_URL"] == settings["GEMINI_MODEL"] == "set"
    )
    assert settings["STUDIO_COMPARE_TAKES"] == "a value that can't be used"
    assert "SOMEBODY_ELSES_SETTING" not in settings
    problems = report["settings_problems"]
    assert any(line.startswith("STUDIO_COMPARE_TAKES: it must be one of") for line in problems)
    assert any(line.startswith("A name theStudio does not know:") for line in problems)
    assert report["providers"]["providers"]["gemini"] == {"call_count": 3}
    assert report["name"].startswith("studio-diagnostics-")
    assert "table_counts" in report["database"]

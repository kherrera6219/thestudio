"""A setting that can't be used is named, and nothing breaks before the switch says so."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from shared_runtime import config, environments, flags
from shared_runtime.settings_report import add_problems, report

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _own_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith(("STUDIO_", "ENVIRONMENT")):
            monkeypatch.delenv(name)


def test_each_kind_is_read_with_its_type_when_it_is_asked_for(monkeypatch) -> None:
    assert config.number("STUDIO_JOB_LEASE_SECONDS") == 60
    monkeypatch.setenv("STUDIO_JOB_LEASE_SECONDS", " 2.5 ")
    assert config.number("STUDIO_JOB_LEASE_SECONDS") == 2.5
    for text, on in (("1", True), ("TRUE", True), ("yes", True), ("on", True), ("0", False)):
        monkeypatch.setenv("STUDIO_UPKEEP", text)
        assert config.flag("STUDIO_UPKEEP") is on
    monkeypatch.setenv("STUDIO_COMPARE_TAKES", "ALL")
    assert config.choice("STUDIO_COMPARE_TAKES") == "all"
    monkeypatch.setenv("LOG_LEVEL", "warning")
    assert config.choice("LOG_LEVEL") == "WARNING"
    monkeypatch.setenv("RENDER_QUEUE", "7")
    assert config.integer("RENDER_QUEUE") == 7
    with pytest.raises(KeyError):
        config.text("STUDIO_NO_SUCH_SETTING")
    with pytest.raises(KeyError):
        config.role_secret("SOMETHING_ELSE")


def test_empty_counts_as_not_set_unless_the_setting_says_otherwise(monkeypatch) -> None:
    monkeypatch.setenv("STUDIO_GEMINI_VIDEO_MODEL", "")
    monkeypatch.setenv("OTEL_TRACING_ENABLED", " ")
    monkeypatch.setenv("OBJECT_STORAGE_ENDPOINT", "")
    assert config.text("STUDIO_GEMINI_VIDEO_MODEL") == "gemini-omni-1.2-flash"
    assert config.flag("OTEL_TRACING_ENABLED") is True
    assert config.text("OBJECT_STORAGE_ENDPOINT") == ""
    assert config.problems("orchestrator") == []


@pytest.mark.parametrize(
    ("name", "value", "read", "used", "told"),
    [
        ("STUDIO_JOB_SWEEP_SECONDS", "often", config.number, 15.0, "the default is used (15)"),
        ("STUDIO_JOB_SWEEP_SECONDS", "0", config.number, 0.1, "0.1 is used"),
        ("STUDIO_MAX_REQUEST_BYTES", "0", config.integer, 2097152, "the default is used"),
        ("STUDIO_MAX_REQUEST_BYTES", "1_000", config.integer, 2097152, "a whole number"),
        ("OTEL_SAMPLING_RATIO", "10", config.number, 1.0, "from 0 to 1"),
        ("STUDIO_COMPARE_TAKES", "sometimes", config.choice, "off", "one of off, sample, all"),
        ("STUDIO_COLOR_MATCH", "maybe", config.flag, True, "it must be on or off"),
        ("STUDIO_RATES_JSON", "[1]", config.text, "[1]", "it must be a JSON object"),
        ("STUDIO_MONTHLY_CAP_USD", "lots", config.text, "lots", "nothing is generated"),
        ("STUDIO_TRASH_DAYS", "0", config.text, "0", "nothing in the trash is removed"),
        ("STUDIO_VIDEO_ROUTES", "photo=gemini", config.text, "photo=gemini", "pairs like"),
        ("ENVIRONMENT", "live", config.text, "live", "counted as production"),
    ],
)
def test_a_bad_value_is_told_with_what_is_used(monkeypatch, name, value, read, used, told) -> None:
    monkeypatch.setenv(name, value)
    assert read(name) == used
    (problem,) = config.problems("orchestrator")
    assert problem.name == name and problem.value == value
    assert told.lower() in str(problem).lower()


def test_an_amount_and_routes_as_people_write_them_are_fine() -> None:
    for name, value in (
        ("STUDIO_MONTHLY_CAP_USD", "$1,500.50"),
        ("STUDIO_VIDEO_ROUTES", "photoreal=gemini, Animation = xai,"),
        ("STUDIO_STORAGE_POLICY_JSON", '{"retention_days": 3}'),
    ):
        assert config.check_value(name, value.lower()) is None, value


def test_a_secret_is_never_shown(monkeypatch, caplog) -> None:
    # Every secret is free text, so none can be wrong today; this holds for one that could.
    setting = config.SETTINGS["RENDER_WORKER_API_KEY"]
    monkeypatch.setitem(
        config.SETTINGS,
        "RENDER_WORKER_API_KEY",
        config.Setting(
            **{f: getattr(setting, f) for f in setting.__slots__}
            | {"pattern": "[0-9a-f]+", "expected": "hex characters"}
        ),
    )
    monkeypatch.setenv("RENDER_WORKER_API_KEY", "my-private-key")
    with caplog.at_level(logging.WARNING):
        (problem,) = config.check_at_start("orchestrator")
    assert problem.value is None and "RENDER_WORKER_API_KEY: it must be hex" in caplog.text
    assert "my-private-key" not in caplog.text
    monkeypatch.setenv("REDIS_URL", "redis://:my-private-key@redis:6379/0")
    told = config.without_secrets()
    assert "RENDER_WORKER_API_KEY" not in told and told["REDIS_URL"] == "redis://:***@redis:6379/0"


def test_a_name_nobody_reads_gets_the_one_that_was_meant() -> None:
    env = {
        "STUDIO_MONTLY_CAP_USD": "200",
        "STUDIO_SOMETHING_ELSE_ENTIRELY": "x",
        "STUDIO_MODE": "studio",
        "STUDIO_01_PRODUCER_SERVICE_API_KEY": "fine",
        "OTHER_PROGRAM": "not ours",
    }
    told = {p.name: str(p) for p in config.problems("orchestrator", env)}
    assert set(told) == {"STUDIO_MONTLY_CAP_USD", "STUDIO_SOMETHING_ELSE_ENTIRELY", "STUDIO_MODE"}
    assert "Did you mean STUDIO_MONTHLY_CAP_USD?" in told["STUDIO_MONTLY_CAP_USD"]
    assert "200" not in told["STUDIO_MONTLY_CAP_USD"]
    assert "nothing reads it since" in told["STUDIO_MODE"]


def test_it_warns_now_and_stops_when_strict(monkeypatch, caplog) -> None:
    monkeypatch.setenv("STUDIO_JOB_SWEEP_SECONDS", "often")
    monkeypatch.setenv("STUDIO_TYPO", "1")
    with caplog.at_level(logging.WARNING):
        assert len(config.check_at_start("orchestrator")) == 2
    assert 'setting STUDIO_JOB_SWEEP_SECONDS is "often"' in caplog.text
    # The render worker does not read it, so it is not its business.
    assert [p.name for p in config.check_at_start("render-worker")] == ["STUDIO_TYPO"]
    for name, value in (("STUDIO_STRICT_SETTINGS", "on"), ("ENVIRONMENT", "staging")):
        with monkeypatch.context() as patch:
            patch.setenv(name, value)
            with pytest.raises(config.SettingsError, match="STUDIO_JOB_SWEEP_SECONDS") as stopped:
                config.check_at_start("orchestrator")
            # A name nobody reads never stops anything.
            assert "STUDIO_TYPO" not in str(stopped.value)
    # The desktop app must never lock the person out.
    monkeypatch.setenv("ENVIRONMENT", "desktop")
    monkeypatch.setenv("STUDIO_STRICT_SETTINGS", "on")
    config.check_at_start("orchestrator")
    config.refuse(["something weak"])


def test_the_environments_have_one_name_each() -> None:
    names = {"": "development", "Dev": "development", "TEST": "development", " prod ": "production"}
    for text, name in {**names, "desktop": "desktop", "Staging": "staging"}.items():
        assert environments.canonical(text) == name
    # A comment behind the value, the mistake that once shipped, must not open anything up.
    assert environments.canonical("development# local") == "production"
    assert [n for n in environments.ENVIRONMENTS if environments.is_strict(n)] == [
        "staging",
        "production",
    ]


def test_a_switch_is_read_and_ends(monkeypatch) -> None:
    assert flags.is_on("STUDIO_COLOR_MATCH") is True
    monkeypatch.setenv("STUDIO_COLOR_MATCH", "off")
    assert flags.is_on("STUDIO_COLOR_MATCH") is False
    with pytest.raises(KeyError):
        flags.is_on("STUDIO_UPKEEP")  # a normal setting
    first = flags.SWITCHES[0]
    assert first not in flags.expired(first.ends) and flags.expired(date(9999, 1, 1))


def test_the_report_tells_a_problem_of_two_services_once(monkeypatch) -> None:
    monkeypatch.setenv("STUDIO_MAX_REQUEST_BYTES", "-1")
    monkeypatch.setenv("GATEWAY_MEDIA_TIMEOUT_SECONDS", "1")
    both = add_problems(report("orchestrator"), report("api-gateway"))
    assert [(p.name, p.services) for p in both.problems] == [
        ("STUDIO_MAX_REQUEST_BYTES", ["orchestrator", "api-gateway"]),
        ("GATEWAY_MEDIA_TIMEOUT_SECONDS", ["api-gateway"]),
    ]
    assert both.environment == "development" and not both.strict
    assert {s.name for s in both.switches} == {s.name for s in flags.SWITCHES}


GOOD = "b2" * 32
SERVER = {
    "ENVIRONMENT": "staging",
    "AUTH_MODE": "api_key",
    "REDIS_URL": f"rediss://:{GOOD}@redis:6380/0",
    "POSTGRES_URL": f"postgresql://studio_app:{GOOD}@pgbouncer:5432/ulr",
    "OBJECT_STORAGE_ACCESS_KEY": "studio",
    "OBJECT_STORAGE_SECRET_KEY": GOOD,
    "INTERNAL_SERVICE_API_KEY": GOOD,
    "RATE_LIMIT_HMAC_KEY": GOOD,
    "MCP_API_KEY": GOOD,
    "RENDER_WORKER_API_KEY": GOOD,
    "APPROVAL_HMAC_SECRET": GOOD,
}
START = {
    "orchestrator": ("services/orchestrator", "import orchestrator.main"),
    "api-gateway": (
        "services/api-gateway",
        "import api_gateway.main; api_gateway.main.auth.validate_startup_auth_config()",
    ),
    "protocol-bus-mcp": ("services/protocol-bus-mcp", "import protocol_bus.mcp_server"),
    "render-worker": ("services/render-worker", "import render_worker.main"),
    "dashboard": ("services/dashboard", "import dashboard.main"),
}


def _start(service: str, **changes: str) -> subprocess.CompletedProcess[str]:
    folder, code = START[service]
    env = {k: v for k, v in {**SERVER, **changes}.items() if v}
    env |= {"PATH": os.environ["PATH"], "OTEL_SDK_DISABLED": "true"}
    env["PYTHONPATH"] = f"{ROOT / folder}{os.pathsep}{ROOT}"
    return subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60
    )


@pytest.mark.parametrize(
    ("service", "changes", "named"),
    [
        ("orchestrator", {"STUDIO_MEDIA_PROVIDER": "sample"}, "STUDIO_MEDIA_PROVIDER=sample"),
        ("orchestrator", {"APPROVAL_HMAC_SECRET": ""}, "APPROVAL_HMAC_SECRET is not set"),
        ("render-worker", {"RENDER_SAMPLE_CLIPS": "1"}, "RENDER_SAMPLE_CLIPS"),
        ("render-worker", {"RENDER_WORKER_API_KEY": "changeme"}, "RENDER_WORKER_API_KEY"),
        ("protocol-bus-mcp", {"MCP_API_KEY": ""}, "MCP_API_KEY must be explicitly set"),
        ("api-gateway", {"GATEWAY_ADMIN_BYPASS": "true"}, "GATEWAY_ADMIN_BYPASS"),
        ("api-gateway", {"AUTH_MODE": "hybrid"}, "OIDC_AUDIENCE must be set"),
        ("api-gateway", {"RATE_LIMIT_HMAC_KEY": ""}, "RATE_LIMIT_HMAC_KEY must be set"),
        ("dashboard", {"API_GATEWAY_URL": "api-gateway"}, "API_GATEWAY_URL"),
    ],
)
def test_staging_refuses_what_the_desktop_app_lives_with(service, changes, named) -> None:
    refused = _start(service, **changes)
    assert refused.returncode != 0 and named in refused.stderr, refused.stderr[-1500:]
    desktop = _start(service, **{**changes, "ENVIRONMENT": "desktop"})
    assert desktop.returncode == 0, desktop.stderr[-1500:]


def test_staging_starts_with_good_settings() -> None:
    for service in START:
        started = _start(service)
        assert started.returncode == 0, started.stderr[-1500:]


CASES = json.loads((ROOT / "tests" / "fixtures" / "settings_cases.json").read_text("utf-8"))


def test_the_checks_are_the_same_as_the_consoles() -> None:
    """settings-check.test.ts runs the same cases against the console's own checks."""
    for name, value, told in CASES["values"]:
        found = config.check_value(name, value)
        assert (found and str(found)) == told, (name, value)
    for name, told in CASES["names"]:
        found = config.unknown_name(name)
        assert (found and str(found)) == told, name

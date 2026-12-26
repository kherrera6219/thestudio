"""Outside development no service starts with a password from the public repository."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from shared_runtime import known_secrets

ROOT = Path(__file__).resolve().parents[2]
GOOD = "a1" * 32
# What each service needs to start in production, with passwords of its own.
ENV = {
    "ENVIRONMENT": "production",
    "AUTH_MODE": "api_key",
    "CORS_ALLOW_ORIGINS": "https://studio.example",
    "REDIS_URL": f"rediss://:{GOOD}@redis:6380/0",
    "POSTGRES_URL": f"postgresql://studio_app:{GOOD}@pgbouncer:5432/ulr",
    "MIGRATION_POSTGRES_URL": f"postgresql://postgres:{GOOD}@postgres:5432/ulr",
    "OBJECT_STORAGE_ACCESS_KEY": "studio",
    "OBJECT_STORAGE_SECRET_KEY": GOOD,
    "INTERNAL_SERVICE_API_KEY": GOOD,
    "RATE_LIMIT_HMAC_KEY": GOOD,
    "MCP_API_KEY": GOOD,
    "RENDER_WORKER_API_KEY": GOOD,
    "APPROVAL_HMAC_SECRET": GOOD,
    "ORCHESTRATOR_API_KEYS": f"{GOOD}=mutate,read",
}
MODULES = {
    "orchestrator": ("services/orchestrator", "orchestrator.settings as s; s.load_settings()"),
    "api-gateway": ("services/api-gateway", "api_gateway.settings"),
    "protocol-bus-mcp": ("services/protocol-bus-mcp", "protocol_bus.mcp_server"),
}


def _start(service: str, **changes: str) -> subprocess.CompletedProcess[str]:
    folder, module = MODULES[service]
    return subprocess.run(
        [sys.executable, "-c", f"import {module}"],
        env={
            "PATH": os.environ["PATH"],
            "PYTHONPATH": f"{ROOT / folder}{os.pathsep}{ROOT}",
            "OTEL_SDK_DISABLED": "true",
            **ENV,
            **changes,
        },
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_each_service_refuses_every_known_password_at_once() -> None:
    known = {
        "REDIS_URL": "redis://:CHANGE_ME_local_dev_redis_password_32chars@redis:6379/0",
        "POSTGRES_URL": "postgresql://studio_app:postgres@postgres:5432/ulr",
        "MIGRATION_POSTGRES_URL": "postgresql://postgres:ci_dev_postgres_password_0@db/ulr",
        "OBJECT_STORAGE_SECRET_KEY": "minioadmin123",
        "INTERNAL_SERVICE_API_KEY": "ci-internal-service-key",
        "ORCHESTRATOR_API_KEYS": f"{GOOD}=read;CHANGE_ME_operator_key=mutate",
        "RENDER_WORKER_API_KEY": "CHANGE_ME_local_dev_render_worker_key_32chars",
        "MCP_API_KEY": "CHANGE_ME_generate_with_openssl_rand_hex_32",
    }
    expected = {
        "orchestrator": set(known),
        "api-gateway": {"REDIS_URL", "INTERNAL_SERVICE_API_KEY", "ORCHESTRATOR_API_KEYS"},
        "protocol-bus-mcp": {"REDIS_URL", "MCP_API_KEY"},
    }
    for service, names in expected.items():
        good = _start(service)
        assert good.returncode == 0, good.stderr[-2000:]
        bad = _start(service, **known)
        assert bad.returncode != 0 and "must not use default" in bad.stderr, service
        told = bad.stderr.rsplit("): ", 1)[1].strip()
        assert set(told.split(", ")) == names
        assert _start(service, ENVIRONMENT="development", **known).returncode == 0


def test_staging_counts_as_outside_development() -> None:
    for environment in ("production", "staging", "Prod "):
        with pytest.raises(RuntimeError, match="A_KEY"):
            known_secrets.refuse_known(environment, {"A_KEY": "changeme", "B_KEY": GOOD})
    for environment in ("development", "", "local", "TEST", "desktop"):
        known_secrets.refuse_known(environment, {"A_KEY": "changeme"})


def test_every_password_in_the_repository_is_known() -> None:
    texts = [(ROOT / ".env.example"), *(ROOT / "deploy").glob("docker-compose*.yaml")]
    for path in texts:
        for value in re.findall(r"CHANGE_ME[A-Za-z0-9_+]*", path.read_text("utf-8")):
            assert known_secrets.is_known(value)
    defaults = re.findall(
        r"\$\{[A-Z_]*(?:PASSWORD|SECRET_KEY|API_KEY):-([^}$]+)\}",
        (ROOT / "deploy" / "docker-compose.yaml").read_text("utf-8"),
    )
    assert defaults and all(known_secrets.is_known(value) for value in defaults)
    ci = (ROOT / "scripts" / "write_ci_env.sh").read_text("utf-8")
    assert all(known_secrets.is_known(v) for v in re.findall(r"ci_dev_\w+", ci))


def test_the_password_in_an_address_is_read_as_it_is_used() -> None:
    assert known_secrets.url_password("postgresql://u:post%67res@h/db") == "postgres"
    assert known_secrets.url_password("postgresql://h/db") == ""
    assert known_secrets.url_password("http://[broken") == ""

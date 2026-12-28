from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
BASE_COMPOSE = ROOT / "deploy" / "docker-compose.yaml"
PROD_COMPOSE = ROOT / "deploy" / "docker-compose.prod.yaml"
PORTS_COMPOSE = ROOT / "deploy" / "docker-compose.ports.yaml"
ENV_EXAMPLE = ROOT / ".env.example"


def _host_bind_defaults_from_port_specs(compose_text: str) -> dict[str, str]:
    defaults: dict[str, str] = {}
    for match in re.finditer(
        r"\$\{(?P<name>[A-Z0-9_]+_HOST_BIND):-(?P<default>[^}]+)\}", compose_text
    ):
        defaults[match.group("name")] = match.group("default")
    return defaults


def _base_and_ports() -> str:
    return "".join(p.read_text(encoding="utf-8") for p in (BASE_COMPOSE, PORTS_COMPOSE))


def test_compose_host_published_ports_default_to_loopback() -> None:
    compose_text = _base_and_ports()
    bind_defaults = _host_bind_defaults_from_port_specs(compose_text)

    expected_bind_vars = {
        "REDIS_HOST_BIND",
        "POSTGRES_HOST_BIND",
        "OBJECT_STORE_HOST_BIND",
        "JAEGER_UI_HOST_BIND",
        "OTLP_GRPC_HOST_BIND",
        "OTLP_HTTP_HOST_BIND",
        "ORCHESTRATOR_HOST_BIND",
        "API_GATEWAY_HOST_BIND",
        "MCP_HOST_BIND",
        "DASHBOARD_HOST_BIND",
        "MISSION_CONTROL_HOST_BIND",
    }

    assert expected_bind_vars <= bind_defaults.keys()
    assert all(bind_defaults[name] == "127.0.0.1" for name in expected_bind_vars)
    assert ":-0.0.0.0}" not in compose_text


def test_env_example_documents_compose_host_bind_controls() -> None:
    env_text = ENV_EXAMPLE.read_text(encoding="utf-8")
    bind_defaults = _host_bind_defaults_from_port_specs(_base_and_ports())

    for bind_var in bind_defaults:
        assert f"{bind_var}=127.0.0.1" in env_text


def test_production_compose_requires_tls_object_storage() -> None:
    prod_text = PROD_COMPOSE.read_text(encoding="utf-8")

    assert 'OBJECT_STORAGE_ENABLED: "true"' in prod_text
    assert 'OBJECT_STORAGE_REQUIRE_TLS: "true"' in prod_text
    assert "Override OBJECT_STORAGE_ENDPOINT to a TLS endpoint" in prod_text


def test_orchestrator_does_not_mount_docker_sock() -> None:
    compose_text = BASE_COMPOSE.read_text(encoding="utf-8")
    orchestrator_start = compose_text.find("\n  orchestrator:")
    next_service = compose_text.find("\n  api-gateway:", orchestrator_start + 1)
    if next_service < 0:
        next_service = compose_text.find("\n  protocol-bus", orchestrator_start + 1)
    block = compose_text[orchestrator_start : next_service if next_service > 0 else None]
    assert "/var/run/docker.sock" not in block
    # theStudio runs no generated code, so nothing in the stack mounts the
    # Docker socket: the sandbox runner and its socket proxy were removed.
    assert "docker.sock" not in compose_text
    assert "sandbox-runner:" not in compose_text


def test_production_compose_uses_canonical_protocol_bus_dedup_ttl() -> None:
    prod_text = PROD_COMPOSE.read_text(encoding="utf-8")

    assert 'MCP_DEDUP_TTL_SECONDS: "600"' in prod_text
    assert "MESSAGE_DEDUP_TTL_SECONDS" not in prod_text


# What each compose file opens on the host, reviewed by hand: "service: host port". The base file
# is what the installed app runs, and the app needs the console and the gateway only.
OPEN_PORTS = {
    "docker-compose.yaml": {"api-gateway: 8200", "mission-control: 3200"},
    "docker-compose.ports.yaml": {
        "redis: 6480",
        "postgres: 5533",
        "pgbouncer: 5534",
        "object-store: 9100",
        "jaeger: 16786",
        "jaeger: 4417",
        "jaeger: 4418",
        "orchestrator: 8201",
        "protocol-bus-mcp: 8202",
        "dashboard: 8280",
    },
    "docker-compose.monitoring.yaml": {
        "prometheus: 9090",
        "alertmanager: 9093",
        "grafana: 3001",
        "loki: 3101",
    },
}


def _compose_files() -> dict[str, dict[str, Any]]:
    """Every compose file's services, with anchors and merges resolved."""
    return {
        path.name: yaml.safe_load(path.read_text(encoding="utf-8")).get("services") or {}
        for path in sorted((ROOT / "deploy").glob("docker-compose*.y*ml"))
    }


def _with_defaults(value: Any) -> str:
    """The value compose uses when nothing is set in the environment."""
    return re.sub(r"\$\{[A-Z0-9_]+(?::?-([^}]*))?\}", lambda m: m.group(1) or "", str(value))


def test_only_the_listed_ports_are_open_and_only_on_this_machine() -> None:
    files = _compose_files()
    assert {"docker-compose.installer.yaml", "docker-compose.prod.yaml"} <= set(files)
    for name, services in files.items():
        opened = set()
        for service, spec in services.items():
            assert spec.get("network_mode") != "host", f"{name}: {service} is on the host's network"
            for port in spec.get("ports") or []:
                # The long form and a bare "8080:8080" would need reading of their own.
                parts = _with_defaults(port).split(":")
                assert len(parts) == 3, f"{name}: {service}: write address:host:container, {port}"
                assert parts[0] == "127.0.0.1", f"{name}: {service} is open to the network: {port}"
                opened.add(f"{service}: {parts[1]}")
        assert opened == OPEN_PORTS.get(name, set()), name


# Which secrets each container gets, reviewed by hand. A stolen container gives away what is
# listed here, so a service has only what its own code reads.
PROVIDER_KEYS = {
    "ANTHROPIC_API_KEY",
    "ELEVENLABS_API_KEY",
    "GEMINI_API_KEY",
    "OPENAI_API_KEY",
    "SEEDANCE_API_KEY",
    "XAI_API_KEY",
}
OPERATOR_KEYS = {
    "INTERNAL_SERVICE_API_KEY",
    "ORCHESTRATOR_ADMIN_API_KEY",
    "ORCHESTRATOR_API_KEYS",
    "ORCHESTRATOR_READONLY_API_KEY",
}
STORAGE_KEYS = {"OBJECT_STORAGE_ACCESS_KEY", "OBJECT_STORAGE_SECRET_KEY"}
SECRETS: dict[str, set[str]] = {
    "postgres": {"POSTGRES_PASSWORD"},
    "pgbouncer": {"DB_PASSWORD"},
    "object-store": {"AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"},
    "orchestrator": PROVIDER_KEYS
    | OPERATOR_KEYS
    | STORAGE_KEYS
    | {"MIGRATION_POSTGRES_URL", "POSTGRES_URL", "REDIS_URL"}
    | {
        "APPROVAL_HMAC_SECRET",
        "PROTOCOL_BUS_API_KEY",
        "RENDER_WORKER_API_KEY",
        "ARTIFACT_SIGNING_KEY_PATH",
    },
    "render-worker": {"RENDER_C2PA_KEY_PATH", "RENDER_WORKER_API_KEY"},
    "api-gateway": OPERATOR_KEYS | {"OIDC_SHARED_SECRET", "RATE_LIMIT_HMAC_KEY", "REDIS_URL"},
    "protocol-bus-mcp": {"MCP_API_KEY", "REDIS_URL"},
    "mission-control": {
        "INTERNAL_SERVICE_API_KEY",
        "MISSION_CONTROL_ADMIN_KEY",
        "MISSION_CONTROL_SESSION_SECRET",
        "ORCHESTRATOR_ADMIN_API_KEY",
        "VAULT_ADMIN_KEY",
    },
    "grafana": {"GF_SECURITY_ADMIN_PASSWORD"},
}
# Named like secrets, but only say how a key is used.
NOT_SECRET = {"AGENT_SERVICE_KEY_MODE", "ARTIFACT_SIGNING_KEY_SOURCE"}


def _environment(spec: dict[str, Any]) -> dict[str, Any]:
    found = spec.get("environment") or {}
    if isinstance(found, list):
        return dict(line.partition("=")[::2] for line in found)
    return found


def _secrets(environment: dict[str, Any]) -> set[str]:
    """The settings that hold a secret, by their name or by what goes into them."""
    secret = re.compile(r"KEY|SECRET|PASSWORD|TOKEN|CREDENTIAL")
    return {
        name
        for name, value in environment.items()
        if (secret.search(name) or secret.search(" ".join(re.findall(r"\$\{(\w+)", str(value)))))
        and name not in NOT_SECRET
        and not re.fullmatch(r"STUDIO_\d\d_\w+_SERVICE_API_KEY", name)
    }


def test_each_container_gets_only_the_secrets_it_uses() -> None:
    given: dict[str, set[str]] = {}
    for name, services in _compose_files().items():
        for service, spec in services.items():
            # A whole .env file would bring every secret in.
            assert "env_file" not in spec, f"{name}: {service} gets a whole env file"
            assert not spec.get("secrets"), f"{name}: {service}: add its secrets to this test"
            given.setdefault(service, set()).update(_secrets(_environment(spec)))
    assert {service: names for service, names in given.items() if names} == SECRETS


def test_only_the_orchestrator_gets_the_ai_provider_keys() -> None:
    for name, services in _compose_files().items():
        for service, spec in services.items():
            text = yaml.safe_dump(spec)
            if service != "orchestrator":
                found = [key for key in PROVIDER_KEYS if key in text]
                assert not found, f"{name}: {service} gets {found}"
                assert "_SERVICE_API_KEY" not in text.replace("INTERNAL_SERVICE_API_KEY", "")


def test_the_running_studio_never_gets_the_owners_account_through_pgbouncer() -> None:
    services = yaml.safe_load(BASE_COMPOSE.read_text(encoding="utf-8"))["services"]
    bouncer, studio = services["pgbouncer"]["environment"], services["orchestrator"]["environment"]
    account = f"{bouncer['DB_USER']}:{bouncer['DB_PASSWORD']}@pgbouncer:"
    assert account in studio["POSTGRES_URL"]
    assert "POSTGRES_APP_USER" in bouncer["DB_USER"]
    owner = services["postgres"]["environment"]
    account = f"{owner['POSTGRES_USER']}:{owner['POSTGRES_PASSWORD']}@postgres:"
    assert account in studio["MIGRATION_POSTGRES_URL"]
    # The services that hold keys know whether they may accept a default one.
    for name in ("orchestrator", "api-gateway", "protocol-bus-mcp"):
        assert services[name]["environment"]["ENVIRONMENT"] == "${ENVIRONMENT:-development}"


def test_both_database_entrypoints_match_the_owners_password_first() -> None:
    base = yaml.safe_load(BASE_COMPOSE.read_text(encoding="utf-8"))["services"]["postgres"]
    assert "./postgres/owner-password.sh:/owner-password.sh:ro" in base["volumes"]
    for name in ("entrypoint.sh", "entrypoint.prod.sh"):
        text = (ROOT / "deploy" / "postgres" / name).read_text(encoding="utf-8")
        assert 0 < text.index("\nmatch_owner_password") < text.index("\nexec docker-entrypoint.sh")


def test_production_has_no_default_passwords() -> None:
    prod = yaml.safe_load(PROD_COMPOSE.read_text(encoding="utf-8"))["services"]
    for service, name in (("postgres", "POSTGRES_PASSWORD"), ("pgbouncer", "DB_PASSWORD")):
        assert ":?" in prod[service]["environment"][name]
    assert ":?" in prod["redis"]["command"][-1]
    assert prod["api-gateway"]["environment"]["ENVIRONMENT"] == "production"


def test_jaeger_and_the_old_dashboard_run_only_when_asked_for() -> None:
    services = yaml.safe_load(BASE_COMPOSE.read_text("utf-8"))["services"]
    optional = {
        name: service["profiles"] for name, service in services.items() if "profiles" in service
    }
    assert optional == {"jaeger": ["tracing"], "dashboard": ["dashboard"]}
    # Compose refuses to start a service that needs one that is switched off.
    for name, service in services.items():
        if name not in optional:
            assert not set(service.get("depends_on") or {}) & set(optional)

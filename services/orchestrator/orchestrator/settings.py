from __future__ import annotations

import logging
import socket
from dataclasses import dataclass
from pathlib import Path

from shared_runtime import config, environments, known_secrets
from shared_runtime.agent_keys import configured_agent_service_key_map

from .agent_registry import active_roster

_AGENT_REGISTRY_IDS = {agent.agent_id for agent in active_roster()}
# The object store's access key is a name, not a secret, but production still wants its own:
# the current default and the one from before 2026-09-27 (MinIO) are refused.
_DEFAULT_OBJECT_STORAGE_ACCESS_KEYS = frozenset({"factory-object-store", "minioadmin"})


@dataclass(frozen=True)
class Settings:
    redis_url: str
    postgres_url: str
    intake_stream: str
    state_stream: str
    max_stream_len: int
    consumer_group: str
    consumer_name: str
    intake_topic: str
    default_priority: str
    producer_name: str
    event_schema_path: Path
    topics_path: Path
    admin_api_key: str
    internal_service_api_key: str
    readonly_api_key: str
    extra_api_keys: str
    object_storage_enabled: bool = True
    object_storage_endpoint: str = "http://object-store:9000"
    object_storage_access_key: str = ""
    object_storage_secret_key: str = ""
    object_storage_bucket: str = "mission-audit-artifacts"
    object_storage_prefix: str = "missions"
    object_storage_region: str = "us-east-1"
    object_storage_timeout_seconds: float = 5.0
    object_storage_retention_days: int = 90
    object_storage_legal_hold_on_fail: bool = True
    object_storage_force_path_style: bool = True
    object_storage_require_tls: bool = False
    # Protocol Bus MCP — typed protocol-lane router (:8090 in-network, :8202 host).
    # protocol_bus_api_key is the shared MCP_API_KEY the bus validates via
    # hmac.compare_digest; producers also send X-Agent-Id matching their sender.
    protocol_bus_url: str = "http://protocol-bus-mcp:8090"
    protocol_bus_api_key: str = ""
    protocol_bus_consumer_enabled: bool = True
    db_pool_min_size: int = 2
    db_pool_max_size: int = 10
    # The database owner's address, straight to Postgres: for migrations (their
    # session-level advisory lock does not survive PgBouncer's transaction
    # pooling), backups, restores, audit retention and the rights of the limited
    # account in ``postgres_url`` (database_access.py). Empty falls back to
    # ``postgres_url``, and the studio then works as that one account.
    migration_postgres_url_override: str = ""
    audit_retention_days: int = 90
    environment: str = "development"
    # "shared" — agents without a dedicated key fall back to the shared service key.
    # "strict" — each agent must have its own key (no shared-identity fallback).
    agent_service_key_mode: str = "shared"
    provider_preflight_required: bool = False

    @property
    def migration_postgres_url(self) -> str:
        """Connection URL for schema migrations (Postgres directly, no bouncer)."""
        return self.migration_postgres_url_override.strip() or self.postgres_url

    @property
    def api_key_roles(self) -> dict[str, set[str]]:
        mapping: dict[str, set[str]] = {}

        if self.admin_api_key:
            mapping[self.admin_api_key] = {"admin", "mutate", "internal", "read"}
        if self.internal_service_api_key:
            # The gateway's own key. It has asked for an administrator before it passes on a
            # backup or a restore; the per-role keys below never get "maintenance".
            mapping[self.internal_service_api_key] = {
                "worker",
                "mutate",
                "internal",
                "read",
                "maintenance",
            }
        if self.readonly_api_key:
            mapping[self.readonly_api_key] = {"read"}

        # Format: "key=role1,role2;otherkey=role3"
        for entry in (part.strip() for part in self.extra_api_keys.split(";") if part.strip()):
            if "=" not in entry:
                continue
            key, roles_csv = entry.split("=", 1)
            roles = {role.strip().lower() for role in roles_csv.split(",") if role.strip()}
            if key.strip() and roles:
                mapping[key.strip()] = roles

        for key in self.agent_service_api_keys.values():
            if key:
                mapping[key] = {"worker", "mutate", "internal", "read"}

        return mapping

    @property
    def agent_service_api_keys(self) -> dict[str, str]:
        return configured_agent_service_key_map(
            config.text("AGENT_SERVICE_API_KEYS"),
            allowed_agent_ids=_AGENT_REGISTRY_IDS,
        )

    def topic_for_state(self, state_value: str) -> str:
        if state_value == "RUNNING":
            return config.text("STATE_TOPIC_RUNNING")
        if state_value == "VERIFIED":
            return config.text("STATE_TOPIC_VERIFIED")
        if state_value == "COMPLETE":
            return config.text("STATE_TOPIC_COMPLETE")
        if state_value == "FAILED":
            return config.text("STATE_TOPIC_FAILED")
        return config.text("STATE_TOPIC_QUEUED", default=self.intake_topic)


def _weak_settings() -> list[str]:
    """What staging and production do not start with, besides known passwords."""
    reasons = [
        f"{name} is not set (openssl rand -hex 32 makes one)"
        for name in ("APPROVAL_HMAC_SECRET", "RENDER_WORKER_API_KEY")
        if not config.text(name)
    ]
    if config.flag("OBJECT_STORAGE_ENABLED") and not config.text("OBJECT_STORAGE_SECRET_KEY"):
        reasons.append("OBJECT_STORAGE_SECRET_KEY is not set, but the object store is on")
    provider = config.choice("STUDIO_MEDIA_PROVIDER")
    if provider != "gemini":
        reasons.append(f"STUDIO_MEDIA_PROVIDER={provider} makes stand-ins instead of films")
    if config.flag("STUDIO_ALLOW_SAMPLE_APPROVAL"):
        reasons.append("STUDIO_ALLOW_SAMPLE_APPROVAL is for tests only")
    return reasons


def load_settings() -> Settings:
    if Path("/app/schemas").exists() and Path("/app/protocol").exists():
        repo_root = Path("/app")
    else:
        repo_root = Path(__file__).resolve().parents[3]

    admin_key = config.text("ORCHESTRATOR_ADMIN_API_KEY")
    readonly_key = config.text("ORCHESTRATOR_READONLY_API_KEY")
    internal_key = config.text("INTERNAL_SERVICE_API_KEY")
    extra_keys = config.text("ORCHESTRATOR_API_KEYS")
    environment = environments.current()
    is_strict = environments.is_strict(environment)
    agent_service_key_mode = config.choice("AGENT_SERVICE_KEY_MODE")
    if is_strict and agent_service_key_mode == "shared":
        logging.getLogger(__name__).warning(
            "SECURITY: agent_service_key_mode=shared in %s — all agents "
            "share one identity. Set AGENT_SERVICE_KEY_MODE=strict so each agent "
            "authenticates with its own dedicated service key.",
            environment,
        )
    if is_strict and not any([admin_key, readonly_key, internal_key, extra_keys.strip()]):
        raise RuntimeError(
            f"ENVIRONMENT={environment} requires at least one of "
            "ORCHESTRATOR_ADMIN_API_KEY, ORCHESTRATOR_READONLY_API_KEY, "
            "INTERNAL_SERVICE_API_KEY, or ORCHESTRATOR_API_KEYS to be set"
        )

    object_storage_access_key = config.text("OBJECT_STORAGE_ACCESS_KEY")
    object_storage_secret_key = config.text("OBJECT_STORAGE_SECRET_KEY")
    if is_strict and object_storage_access_key in _DEFAULT_OBJECT_STORAGE_ACCESS_KEYS:
        raise RuntimeError(
            f"ENVIRONMENT={environment} must not use the default object-storage "
            "credentials — set OBJECT_STORAGE_ACCESS_KEY and "
            "OBJECT_STORAGE_SECRET_KEY to real production credentials."
        )
    redis_url = config.text("REDIS_URL")
    postgres_url = config.text("POSTGRES_URL")
    owner_url = config.text("MIGRATION_POSTGRES_URL")
    known_secrets.refuse_known(
        environment,
        {
            "REDIS_URL": known_secrets.url_password(redis_url),
            "POSTGRES_URL": known_secrets.url_password(postgres_url),
            "MIGRATION_POSTGRES_URL": known_secrets.url_password(owner_url),
            "OBJECT_STORAGE_SECRET_KEY": object_storage_secret_key,
            "ORCHESTRATOR_ADMIN_API_KEY": admin_key,
            "ORCHESTRATOR_READONLY_API_KEY": readonly_key,
            "INTERNAL_SERVICE_API_KEY": internal_key,
            "ORCHESTRATOR_API_KEYS": known_secrets.list_keys(extra_keys),
            "RENDER_WORKER_API_KEY": config.text("RENDER_WORKER_API_KEY"),
            "PROTOCOL_BUS_API_KEY": config.text("PROTOCOL_BUS_API_KEY"),
            "MCP_API_KEY": config.text("MCP_API_KEY"),
            "APPROVAL_HMAC_SECRET": config.text("APPROVAL_HMAC_SECRET"),
        },
    )
    config.refuse(_weak_settings())

    return Settings(
        redis_url=redis_url,
        postgres_url=postgres_url,
        # Migrations take a session-level advisory lock and must run on a stable
        # session. PgBouncer transaction pooling reassigns the backend (and runs
        # DISCARD ALL) between statements, silently dropping that lock — so point
        # migrations directly at Postgres. Empty falls back to postgres_url.
        migration_postgres_url_override=owner_url,
        db_pool_min_size=config.integer("DB_POOL_MIN_SIZE"),
        db_pool_max_size=config.integer("DB_POOL_MAX_SIZE"),
        audit_retention_days=config.integer("AUDIT_RETENTION_DAYS"),
        object_storage_endpoint=config.text("OBJECT_STORAGE_ENDPOINT"),
        object_storage_access_key=object_storage_access_key,
        object_storage_secret_key=object_storage_secret_key,
        intake_stream=config.text("INTAKE_STREAM"),
        state_stream=config.text("STATE_STREAM"),
        max_stream_len=config.integer("MAX_STREAM_LEN"),
        consumer_group=config.text("MISSION_CONSUMER_GROUP"),
        consumer_name=config.text(
            "MISSION_CONSUMER_NAME", default=f"orchestrator-{socket.gethostname()}"
        ),
        intake_topic=config.text("INTAKE_TOPIC"),
        default_priority=config.text("DEFAULT_EVENT_PRIORITY"),
        producer_name=config.text("ORCHESTRATOR_PRODUCER"),
        event_schema_path=Path(
            config.text(
                "EVENT_SCHEMA_PATH",
                default=str(repo_root / "schemas" / "event.envelope.schema.json"),
            )
        ),
        topics_path=Path(
            config.text("TOPICS_PATH", default=str(repo_root / "protocol" / "topics.yaml"))
        ),
        admin_api_key=admin_key,
        internal_service_api_key=internal_key,
        readonly_api_key=readonly_key,
        extra_api_keys=extra_keys,
        object_storage_enabled=config.flag("OBJECT_STORAGE_ENABLED")
        and bool(config.text("OBJECT_STORAGE_ENDPOINT")),
        object_storage_bucket=config.text("OBJECT_STORAGE_BUCKET"),
        object_storage_prefix=config.text("OBJECT_STORAGE_PREFIX"),
        object_storage_region=config.text("OBJECT_STORAGE_REGION"),
        object_storage_timeout_seconds=config.number("OBJECT_STORAGE_TIMEOUT_SECONDS"),
        object_storage_retention_days=config.integer("OBJECT_STORAGE_RETENTION_DAYS"),
        object_storage_legal_hold_on_fail=config.flag("OBJECT_STORAGE_LEGAL_HOLD_ON_FAIL"),
        object_storage_force_path_style=config.flag("OBJECT_STORAGE_FORCE_PATH_STYLE"),
        object_storage_require_tls=config.flag("OBJECT_STORAGE_REQUIRE_TLS"),
        # In-network the bus listens on :8090 (the :8202 in compose is the host
        # port mapping). PROTOCOL_BUS_API_KEY is the canonical name; MCP_API_KEY
        # is accepted as a backward-compatible alias since the bus validates that
        # single shared key.
        protocol_bus_url=config.text("PROTOCOL_BUS_URL"),
        protocol_bus_api_key=(config.text("PROTOCOL_BUS_API_KEY") or config.text("MCP_API_KEY")),
        protocol_bus_consumer_enabled=config.flag("PROTOCOL_BUS_CONSUMER_ENABLED"),
        environment=environment,
        agent_service_key_mode=agent_service_key_mode,
        provider_preflight_required=config.flag("PROVIDER_PREFLIGHT_REQUIRED"),
    )

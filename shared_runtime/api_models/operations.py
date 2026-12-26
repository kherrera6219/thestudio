"""Operations: the crew, alerts, the state of the services and the live stream."""

from __future__ import annotations

from typing import Annotated, Any, Literal, NotRequired, TypedDict

from pydantic import Field


class ServiceName(TypedDict):
    name: str
    status: str


class GatewayHealth(TypedDict):
    ok: bool
    service: str
    version: str
    build: str
    orchestrator_url: str
    orchestrator_healthy: bool
    redis_url: str
    redis_healthy: bool
    intake_stream: str
    state_stream: str
    intake_topic: str
    auth_mode: str
    oidc_role_required: str | None
    oidc_operator_role_required: str | None
    oidc_enforce_operator_routes: bool


class GatewayReady(TypedDict):
    ready: bool
    service: str
    version: str
    build: str
    orchestrator_healthy: bool
    database_healthy: bool
    redis_healthy: bool


class RuntimeState(TypedDict):
    redis_ready: bool
    db_ready: bool
    protocol_ready: bool
    object_storage_ready: bool | None


class SummaryRuntime(RuntimeState):
    jaeger_ready: Annotated[
        bool | None, Field(description="Null when tracing is off or not installed.")
    ]


class LaneActivity(TypedDict):
    messages_queued_total: float
    messages_deduplicated_total: float
    messages_replayed_total: float
    dlq_writes_total: float
    dlq_depth: int | None


class LaneSnapshot(TypedDict):
    generated_at: str
    redis_ready: bool
    lanes: dict[str, LaneActivity]


class DatabasePool(TypedDict):
    initialized: bool
    min_size: int
    max_size: int
    pool_size: NotRequired[int]
    pool_available: NotRequired[int]
    requests_waiting: NotRequired[int]


class DatabaseDiagnostics(TypedDict):
    pool: DatabasePool
    latest_migration_version: str | None
    migration_count: int
    table_counts: dict[str, int]
    retention_days_default: int


class OperationsSummary(TypedDict):
    generated_at: str
    runtime: SummaryRuntime
    production_status_counts: dict[str, int]
    waiting_production_ids: Annotated[
        list[str], Field(description="They wait for a decision or a screening.")
    ]
    lane_activity: Annotated[
        LaneSnapshot | None, Field(description="Null while the protocol bus is away.")
    ]
    database_diagnostics: DatabaseDiagnostics | None


class JobRole(TypedDict):
    title: str
    primary_function: str
    scope: str


class GuidanceNote(TypedDict):
    kind: Literal["type", "style"]
    key: str
    text: str


class PersonaProtocol(TypedDict):
    primary_code: str
    primary_name: str
    primary_purpose: str
    message_format: str
    supported_codes: list[str]
    supported_names: list[str]


class ModelRouting(TypedDict, total=False):
    provider: str
    model: str
    mode: str
    thinking_level: str | None
    fallback_provider: str | None
    fallback_model: str | None


class ApiConfiguration(TypedDict):
    api_key_env_var: str
    api_slot_id: str
    context_window_tokens: int
    cached_content: list[str]
    model_routing: ModelRouting


class Standard(TypedDict):
    standard_id: str
    framework: str
    version: str
    role_mapping: str
    focus_areas: list[str]


class EvidenceSource(TypedDict):
    source_id: str
    title: str
    organization: str
    version: str
    url: str
    last_verified: str
    applicability: str


class PersonaProfile(TypedDict):
    """What a role is asked to be and to do."""

    job_role: JobRole
    education_certifications: list[str]
    traits_skills: list[str]
    methods_procedures: list[str]
    quality_standards: list[str]
    avoid: list[str]
    project_guidance: list[GuidanceNote]
    tools: list[str]
    master_instruction: str
    protocol: PersonaProtocol
    api_configuration: ApiConfiguration
    standards_alignment: list[Standard]
    evidence_sources: list[EvidenceSource]


class CrewMember(TypedDict):
    """One of the studio's roles and what it is doing."""

    index: int
    agent_id: str
    short_code: str
    name: str
    tier: str
    pod: str
    role: str
    category: str
    specialties: list[str]
    state: Literal["IDLE", "ACTIVE", "RUNNING", "VERIFYING", "ERROR", "PAUSED"]
    queue_depth: int
    workload_pct: float
    last_heartbeat_iso: str
    heartbeat_age_seconds: float | None
    heartbeat_source: Literal["live", "stale", "heuristic"]
    live_health_probe: bool
    latency_ms: float | None
    rss_bytes: int | None
    active_production_ids: list[str]
    runtime_class: Literal["shared_worker", "synthesized_heartbeat"]
    persona_profile: PersonaProfile
    model_tier: Literal["flagship", "advanced", "economy"]
    online: bool
    online_in_build_pr: int
    runs_as: Annotated[
        Literal["model", "shared", "step"],
        Field(description="Its own model calls, another role's, or a fixed step."),
    ]
    done_by: Annotated[str | None, Field(description="The role that covers a shared one.")]


class WaitingProduction(TypedDict):
    production_id: str
    title: str
    reason: Literal["decision", "screening"]
    since: str


class Backlog(TypedDict):
    status_counts: dict[str, int]
    active: int
    waiting_on_you: list[WaitingProduction]


class Crew(TypedDict):
    generated_at: str
    total_agents: int
    roster: str
    runtime: RuntimeState
    production_backlog: Backlog
    tier_counts: dict[str, int]
    pod_counts: dict[str, int]
    state_counts: dict[str, int]
    agents: list[CrewMember]
    runtime_error: NotRequired[str]


class DataSystem(TypedDict):
    name: str
    status: str
    usage: list[str]


class BusTopics(TypedDict):
    publish_topics: list[str]
    consume_topics: list[str]


class ModelChoice(ModelRouting, total=False):
    profile: str
    rank: str
    reason: str


class CrewIntegration(TypedDict):
    index: int
    agent_id: str
    name: str
    short_code: str
    tier: str
    pod: str
    role: str
    category: str
    specialties: list[str]
    protocols: list[str]
    protocol_bus: BusTopics
    data_systems: list[DataSystem]
    llm_recommendation: ModelChoice
    persona_profile: PersonaProfile


class CrewIntegrations(TypedDict):
    generated_at: str
    total_agents: int
    agents: list[CrewIntegration]
    protocols: list[str]
    data_systems: list[str]
    implemented_data_plane: list[str]
    planned_data_plane: list[str]
    reserved_data_plane: list[str]
    feature_flagged_data_plane: list[str]
    llm_strategy_version: str
    llm_provider_counts: dict[str, int]
    llm_model_counts: dict[str, int]
    persona_profile_framework: str
    persona_profile_sections: list[str]
    persona_profile_extensions: list[str]
    standards_evidence_last_verified: str


class ActivityEvent(TypedDict):
    """The newest change of one production."""

    production_id: str
    title: str
    event_type: str
    previous_state: str | None
    new_state: str
    run_status: str | None
    ts: str
    cursor: Annotated[str, Field(description="Where the next older changes start.")]


class CrewEvent(TypedDict):
    event_id: int
    agent_id: str
    event_type: str
    previous_state: str | None
    new_state: str | None
    payload: dict[str, Any]
    created_at: str


class Alert(TypedDict):
    alert_id: str
    severity: Literal["critical", "high", "medium", "low"]
    state: Literal["open", "acknowledged", "resolved"]
    title: str
    source: str
    created_at: str
    recommendation: str
    production_ids: NotRequired[list[str]]


class HealthItem(TypedDict):
    """One thing that was checked. It never holds a title or the text of an error."""

    id: Annotated[
        str,
        Field(
            description="`service:<name>`, `disk`, `backup`, `restore_test`, `job:<job id>`, "
            "`spend:<production id>`, `spend:month` or `errors`; `jobs` and `spend` when "
            "there is nothing to say about any."
        ),
    ]
    area: Literal["services", "disk", "backups", "jobs", "spending", "errors"]
    state: Literal["ok", "warning", "critical", "unknown"]
    title: str
    detail: str
    fix: Annotated[str | None, Field(description="What to do. Null when there is nothing to.")]
    since: str | None
    version: NotRequired[str]
    production_id: NotRequired[str]
    request_id: NotRequired[Annotated[str, Field(description="The job's reference number.")]]
    count: NotRequired[Annotated[int, Field(description="Errors of the past day.")]]
    references: NotRequired[list[str]]


class StudioHealth(TypedDict):
    checked_at: str
    items: list[HealthItem]


class AlertState(TypedDict):
    alert_id: str
    state: str


class StreamEvent(TypedDict):
    """The data of one ``state_event`` on the live stream."""

    stream_id: str
    event_type: str
    mission_id: str | None
    state: str | None
    topic: str | None
    producer: str | None
    created_at: str | None
    payload: dict[str, Any]

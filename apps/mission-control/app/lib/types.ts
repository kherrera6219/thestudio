/** One production's latest status change, newest first, from /v1/operations/events. */
export type ProductionActivityEvent = {
  production_id: string;
  title?: string;
  previous_state: string | null;
  new_state: string;
  event_type: string;
  /** The last production run's outcome (metadata.pipeline.status), if it has run. */
  run_status?: string | null;
  ts: string;
  /** Where the next older changes start. */
  cursor?: string;
};

export type LiveStateStreamEvent = {
  stream_id: string;
  event_type: string;
  mission_id: string | null;
  state: string | null;
  topic: string | null;
  producer: string | null;
  created_at: string | null;
  payload: Record<string, unknown>;
};

export type AgentRuntimeClass = "shared_worker" | "synthesized_heartbeat";


export type BusEventRecord = {
  id: string;
  ts: string;
  protocol: "ALPHA" | "BETA" | "DELTA" | "SIGMA" | "OMEGA" | "RHO";
  producer: string;
  consumer?: string;
  message_type?: string;
  topic: string;
  summary: string;
  priority: "NORMAL" | "HIGH";
  payload?: Record<string, unknown>;
};

export type AlertRecord = {
  id: string;
  title: string;
  severity: "critical" | "high" | "medium" | "low";
  state: "open" | "acknowledged" | "resolved";
  source: string;
  createdAt: string;
  recommendation: string;
};

export type GatewayHealth = {
  ok: boolean;
  service: string;
  orchestrator_url: string;
  orchestrator_healthy: boolean;
  redis_url: string;
  redis_healthy: boolean;
  intake_stream: string;
  intake_topic: string;
};

export type ProtocolBusLaneName = "alpha" | "beta" | "delta" | "sigma" | "omega" | "rho";

export type ProtocolBusLaneActivity = {
  messages_queued_total: number;
  dlq_writes_total: number;
  messages_deduplicated_total: number;
  messages_replayed_total: number;
  dlq_depth: number | null;
};

export type ProtocolBusLaneActivitySnapshot = {
  generated_at: string;
  redis_ready: boolean;
  lanes: Partial<Record<ProtocolBusLaneName, ProtocolBusLaneActivity>>;
};

export type OperationsSummary = {
  generated_at: string;
  runtime: {
    redis_ready: boolean;
    db_ready: boolean;
    object_storage_ready?: boolean | null;
    jaeger_ready?: boolean | null;
    protocol_ready: boolean;
    consumer_running: boolean;
  };
  // Productions by status (draft, brief_locked, in_production, in_review, delivered,
  // cancelled), over the newest 200.
  production_status_counts: Record<string, number>;
  // Productions waiting on the operator: a shoot decision or a screening.
  waiting_production_ids: string[];
  active_lifecycle_tasks: number;
  // PBLA-05: null when protocol-bus-mcp is unreachable — never blocks the
  // rest of the summary.
  lane_activity: ProtocolBusLaneActivitySnapshot | null;
  // Completion plan Phase 4: internal PostgreSQL diagnostics. Null when the
  // database is not ready or the orchestrator predates the field.
  database_diagnostics?: DatabaseDiagnostics | null;
};

export type DatabaseDiagnostics = {
  pool: {
    initialized: boolean;
    min_size: number;
    max_size: number;
    pool_size?: number;
    pool_available?: number;
    requests_waiting?: number;
  };
  latest_migration_version: string;
  migration_count: number;
  table_counts: Record<string, number>;
  retention_days_default: number;
};

export type OperationsAlertRecord = {
  alert_id: string;
  severity: "critical" | "high" | "medium" | "low";
  state: "open" | "acknowledged" | "resolved";
  title: string;
  source: string;
  created_at: string;
  recommendation: string;
};

export type OperationsAgentState = "IDLE" | "ACTIVE" | "RUNNING" | "VERIFYING" | "ERROR" | "PAUSED";

export type OperationsAgentPersonaProfile = {
  job_role: {
    title: string;
    primary_function: string;
    scope: string;
  };
  education_certifications: string[];
  traits_skills: string[];
  methods_procedures: string[];
  quality_standards?: string[];
  avoid?: string[];
  project_guidance?: Array<{ kind: "type" | "style"; key: string; text: string }>;
  tools: string[];
  master_instruction: string;
  protocol: {
    primary_code: string;
    primary_name: string;
    primary_purpose: string;
    message_format: string;
    supported_codes: string[];
    supported_names: string[];
  };
  api_configuration: {
    api_key_env_var: string;
    api_slot_id: string;
    context_window_tokens: number;
    cached_content: string[];
    model_routing: {
      provider: string;
      model: string;
      [key: string]: unknown;
    };
  };
  standards_alignment: Array<{
    standard_id: string;
    framework: string;
    version: string;
    role_mapping: string;
    focus_areas: string[];
  }>;
  evidence_sources: Array<{
    source_id: string;
    title: string;
    organization: string;
    version: string;
    url: string;
    last_verified: string;
    applicability: string;
  }>;
};

export type AgentHeartbeatSource = "live" | "stale" | "heuristic";

export type OperationsAgentRecord = {
  index: number;
  agent_id: string;
  short_code: string;
  name: string;
  tier: string;
  pod: string;
  role: string;
  category: string;
  specialties: string[];
  state: OperationsAgentState;
  queue_depth: number;
  workload_pct: number;
  last_heartbeat_iso: string;
  heartbeat_age_seconds?: number | null;
  heartbeat_source?: AgentHeartbeatSource | null;
  /** The productions this role is working on now. */
  active_production_ids: string[];
  runtime_class: AgentRuntimeClass;
  persona_profile: OperationsAgentPersonaProfile;
  /** Studio roles only: the role's model tier. */
  model_tier?: "flagship" | "advanced" | "economy";
  /** Studio roles only: false until the role's build-out PR lands. */
  online?: boolean;
  /** Studio roles only: the build-out PR that brings the role online. */
  online_in_build_pr?: number;
  /** How the job gets done: its own model calls, another role's, or a fixed studio step. */
  runs_as?: "model" | "shared" | "step";
  /** Set when `runs_as` is "shared": the role that covers this one. */
  done_by?: string | null;
};

export type OperationsAgentsSnapshot = {
  generated_at: string;
  total_agents: number;
  /** Always "studio" since build-out PR 10d removed the factory roster. */
  roster?: "studio";
  runtime: {
    redis_ready: boolean;
    db_ready: boolean;
    protocol_ready: boolean;
    consumer_running: boolean;
  };
  production_backlog: {
    status_counts: Record<string, number>;
    /** Productions not yet delivered or cancelled. */
    active: number;
    waiting_on_you: {
      production_id: string;
      title: string;
      reason: "decision" | "screening";
      since: string;
    }[];
  };
  tier_counts: Record<string, number>;
  pod_counts: Record<string, number>;
  state_counts: Record<string, number>;
  agents: OperationsAgentRecord[];
  runtime_error?: string;
};

export type OperationsAgentIntegrationRecord = {
  agent_id: string;
  name: string;
  short_code: string;
  tier: string;
  pod: string;
  llm_recommendation: {
    provider: string;
    model: string;
    [key: string]: unknown;
  };
  persona_profile: OperationsAgentPersonaProfile;
};

export type OperationsAgentIntegrationsSnapshot = {
  generated_at: string;
  total_agents: number;
  persona_profile_framework: string;
  persona_profile_sections: string[];
  llm_strategy_version: string;
  llm_provider_counts: Record<string, number>;
  llm_model_counts: Record<string, number>;
  agents: OperationsAgentIntegrationRecord[];
};

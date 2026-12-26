/** Made-up records in the shapes the services answer with. */
import type { StudioAsset, StudioMaster, StudioProduction, StudioProductionDetail, StudioScene, StudioShot } from "../api-client";
import type { OperationsAgentRecord, OperationsAgentsSnapshot, OperationsSummary } from "../types";

export const AT = "2026-12-20T10:00:00.000Z";

export function production(over: Partial<StudioProductionDetail> = {}): StudioProductionDetail {
  return {
    production_id: "prod-1",
    title: "Paper Boat",
    status: "draft",
    tier: "short",
    target_runtime_s: 75,
    cost_actual_usd: 0,
    cost_cap_usd: null,
    cost_estimate_usd: null,
    cost_remaining_usd: null,
    created_at: AT,
    updated_at: AT,
    created_by: "me",
    project_id: null,
    mission_id: null,
    brief_locked_at: null,
    brief: { logline: "A paper boat crosses a rainy city.", content_type: "narrative" },
    metadata: {},
    scenes: [],
    running_job: null,
    interrupted_run: null,
    stopped_run: null,
    step_problem: null,
    ...over,
  };
}

/** Answers `GET /v1/productions` as the gateway does: filters, pages of 50, totals, and the trash. */
export function productionList<T extends StudioProduction>(films: T[], trash: T[] = []) {
  return ({ query }: { query: URLSearchParams }) => {
    const statuses = query.get("status")?.split(",");
    const words = query.get("q")?.toLowerCase() ?? "";
    const found = (query.get("trash") ? trash : films).filter(
      (film) => (!statuses || statuses.includes(film.status)) && film.title.toLowerCase().includes(words),
    );
    const from = Number(query.get("cursor") ?? 0);
    const to = from + Number(query.get("limit") ?? 50);
    const status_counts: Record<string, number> = {};
    for (const film of films) status_counts[film.status] = (status_counts[film.status] ?? 0) + 1;
    return {
      productions: found.slice(from, to),
      total: found.length,
      status_counts,
      next_cursor: to < found.length ? String(to) : null,
    };
  };
}

export function shot(id: string, over: Partial<StudioShot> = {}): StudioShot {
  return {
    id,
    scene_id: "scene-1",
    ordinal: 0,
    description: `What happens in ${id}`,
    duration_s: 4,
    status: "planned",
    dialogue: "",
    narration: "",
    characters: [],
    location: null,
    camera: null,
    style: null,
    vfx: false,
    selected_take_id: null,
    metadata: {},
    created_at: AT,
    updated_at: AT,
    ...over,
  };
}

export function scene(id: string, title: string, shots: StudioShot[]): StudioScene {
  return { id, title, shots, ordinal: 0, summary: null, act: "", chapter: "" };
}

export function asset(id: string, over: Partial<StudioAsset> = {}): StudioAsset {
  return {
    asset_id: id,
    production_id: "prod-1",
    kind: "video",
    role: "take",
    shot_id: "S1",
    uri: `s3://studio/${id}.mp4`,
    mime_type: "video/mp4",
    duration_s: 4,
    provider: "gemini",
    model: "omni",
    cost_usd: 1.2,
    width: 1080,
    height: 1920,
    content_digest: null,
    metadata: {},
    created_at: AT,
    ...over,
  };
}

export function master(
  id: string,
  metadata: StudioMaster["metadata"] = {},
  over: Partial<StudioMaster> = {},
): StudioMaster {
  return asset(id, {
    role: "master",
    shot_id: null,
    duration_s: 12,
    cost_usd: 0,
    provider: null,
    model: null,
    metadata: { platform: "tiktok", aspect_ratio: "9:16", revision: 1, ...metadata },
    ...over,
  });
}

export function summary(over: Partial<OperationsSummary> = {}): OperationsSummary {
  return {
    generated_at: AT,
    runtime: {
      redis_ready: true,
      db_ready: true,
      object_storage_ready: true,
      jaeger_ready: null,
      protocol_ready: true,
    },
    production_status_counts: {},
    waiting_production_ids: [],
    lane_activity: null,
    database_diagnostics: null,
    ...over,
  };
}

export function health(over: object = {}) {
  return { ok: true, redis_healthy: true, orchestrator_healthy: true, ...over };
}

export function agent(id: string, name: string, over: Partial<OperationsAgentRecord> = {}): OperationsAgentRecord {
  return {
    index: 1,
    agent_id: id,
    short_code: id,
    name,
    tier: "lead",
    pod: "story",
    role: `${name} role`,
    category: "creative",
    specialties: ["Pacing"],
    state: "IDLE",
    heartbeat_age_seconds: null,
    heartbeat_source: "live",
    live_health_probe: false,
    latency_ms: null,
    rss_bytes: null,
    model_tier: "economy",
    online: true,
    online_in_build_pr: 0,
    done_by: null,
    queue_depth: 0,
    workload_pct: 0,
    last_heartbeat_iso: AT,
    active_production_ids: [],
    runtime_class: "shared_worker",
    runs_as: "model",
    persona_profile: {
      job_role: { title: `Senior ${name}`, primary_function: "Direct", scope: "The whole film" },
      education_certifications: ["Film school"],
      traits_skills: ["Patient"],
      methods_procedures: ["Reads the brief first"],
      quality_standards: ["Clear story"],
      avoid: ["Cliches"],
      project_guidance: [{ kind: "type", key: "music_video", text: "Cut on the beat" }],
      tools: ["Editor"],
      master_instruction: "Serve the story.",
      protocol: {
        primary_code: "A",
        primary_name: "Alpha",
        primary_purpose: "Directives",
        message_format: "json",
        supported_codes: [],
        supported_names: [],
      },
      api_configuration: {
        api_key_env_var: "",
        api_slot_id: "",
        context_window_tokens: 1,
        cached_content: [],
        model_routing: { provider: "gemini", model: "gemini-4-carbon" },
      },
      standards_alignment: [
        { standard_id: "s1", framework: "House style", version: "2", role_mapping: "Story", focus_areas: [] },
      ],
      evidence_sources: [
        {
          source_id: "e1",
          title: "On directing",
          organization: "Guild",
          version: "1",
          url: "https://example.com/directing",
          last_verified: AT,
          applicability: "",
        },
      ],
    },
    ...over,
  };
}

export function crew(agents: OperationsAgentRecord[], over: Partial<OperationsAgentsSnapshot> = {}): OperationsAgentsSnapshot {
  return {
    generated_at: AT,
    total_agents: agents.length,
    roster: "movie-studio",
    runtime: { redis_ready: true, db_ready: true, protocol_ready: true, object_storage_ready: null },
    production_backlog: { status_counts: { delivered: 4 }, active: 2, waiting_on_you: [] },
    tier_counts: {},
    pod_counts: { story: 1, camera: 2 },
    state_counts: {},
    agents,
    ...over,
  };
}

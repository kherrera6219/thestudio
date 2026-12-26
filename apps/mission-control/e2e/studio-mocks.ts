/** The studio's answers for the browser tests, so that they need no running services. */
import type { Page, Request } from "@playwright/test";

import { studioHealth } from "./test-helpers";

/** What the studio answers: a body, or a function that makes one. */
export type Answer = object | ((request: Request) => unknown);

/** An answer with another status than 200. */
export class Reply {
  constructor(
    readonly status: number,
    readonly body: unknown,
  ) {}
}
export const refusal = (status: number, detail: string) => new Reply(status, { detail });

/**
 * Answers the console's requests from a table of "GET /v1/productions" and the like. What is
 * not in it does not exist. The table may change while the page is open.
 */
export async function answerStudio(page: Page, answers: Record<string, Answer>): Promise<void> {
  await page.route("**/api/gateway/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace(/^\/api\/gateway(?=\/)/, "");
    const answer = answers[`${request.method()} ${path}`] ?? refusal(404, "Not mocked");
    const given = typeof answer === "function" ? await answer(request) : answer;
    const { status, body } = given instanceof Reply ? given : new Reply(200, given);
    await route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
  });
}

/** The first-visit tour would cover the page. */
export const withoutTour = (page: Page) =>
  page.addInitScript(() => localStorage.setItem("hgr-tour-seen-v1", "1"));

export const WRITER = "STUDIO-05-SCREENWRITER";

function personaProfile(agentId: string) {
  return {
    job_role: {
      title: "Screenwriter",
      primary_function: "Write the script",
      scope: "Every scene and every line",
    },
    education_certifications: ["B.S. Computer Science", "SRE Practitioner"],
    traits_skills: ["Systems thinking", "Incident triage"],
    methods_procedures: ["Runbook-first diagnostics", "Risk-first planning"],
    quality_standards: ["Every incident has an owner"],
    avoid: ["Guessing at a cause"],
    project_guidance: [{ kind: "type", key: "music_video", text: "Follow the music" }],
    tools: ["Prometheus", "Grafana", "Playwright"],
    master_instruction: "Deliver safely with measurable reliability outcomes.",
    protocol: {
      primary_code: "ALPHA",
      primary_name: "Directive",
      primary_purpose: "The orders",
      message_format: "JSON",
      supported_codes: ["ALPHA", "BETA"],
      supported_names: ["Directive", "Production"],
    },
    api_configuration: {
      api_key_env_var: "GEMINI_API_KEY",
      api_slot_id: `${agentId}-API-KEY`,
      context_window_tokens: 32_000,
      cached_content: [],
      model_routing: {
        provider: "openai",
        model: "gpt-5.5",
      },
    },
    standards_alignment: [
      {
        standard_id: "NIST-CSF-2.0",
        framework: "NIST CSF",
        version: "2.0",
        role_mapping: "Operational resilience",
        focus_areas: ["Detect", "Respond"],
      },
    ],
    evidence_sources: [
      {
        source_id: "NIST-CSF-2.0",
        title: "NIST Cybersecurity Framework",
        organization: "NIST",
        version: "2.0",
        url: "https://www.nist.gov/cyberframework",
        last_verified: "2026-03-03T00:00:00.000Z",
        applicability: "How the studio runs",
      },
    ],
  };
}

/** A studio that runs, with one role on the crew and no productions. */
export const idleStudio = (): Record<string, Answer> => ({
  "GET /health": { ok: true, service: "api-gateway", orchestrator_healthy: true, redis_healthy: true },
  "GET /readyz": { ready: true },
  "GET /v1/operations/health": studioHealth(),
  "GET /v1/operations/agents": () => ({
    generated_at: new Date().toISOString(),
    total_agents: 1,
    runtime: { redis_ready: true, db_ready: true, protocol_ready: true },
    production_backlog: { status_counts: { in_production: 1 }, active: 1, waiting_on_you: [] },
    tier_counts: { specialist: 1 },
    pod_counts: { story: 1 },
    state_counts: { RUNNING: 1 },
    agents: [
      {
        index: 5,
        agent_id: WRITER,
        short_code: "WRITER",
        name: "Screenwriter",
        tier: "specialist",
        pod: "story",
        role: "Writes the script",
        category: "story",
        specialties: ["dialogue", "structure"],
        state: "RUNNING",
        queue_depth: 1,
        workload_pct: 60,
        last_heartbeat_iso: new Date().toISOString(),
        runtime_class: "shared_worker",
        heartbeat_source: "live",
        active_production_ids: ["prod-1"],
        persona_profile: personaProfile(WRITER),
      },
    ],
  }),
  "GET /v1/operations/agent-integrations": {
    generated_at: new Date().toISOString(),
    total_agents: 1,
    llm_provider_counts: { openai: 1 },
    llm_model_counts: { "gpt-5.5": 1 },
    agents: [
      {
        agent_id: WRITER,
        name: "Screenwriter",
        short_code: "WRITER",
        tier: "specialist",
        pod: "story",
        llm_recommendation: { provider: "openai", model: "gpt-5.5" },
        persona_profile: personaProfile(WRITER),
      },
    ],
  },
});

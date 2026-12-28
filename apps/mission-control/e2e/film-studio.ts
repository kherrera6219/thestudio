/** One film from the first idea to its delivery, as the studio would answer. */
import type { Page } from "@playwright/test";

import { answerStudio, refusal, Reply, type Answer } from "./studio-mocks";

export const PID = "prod-e2e-001";
const FILM = `/v1/productions/${PID}`;

export type MockProduction = {
  status: string;
  brief: Record<string, unknown>;
  metadata: Record<string, unknown>;
  scenes: unknown[];
  [key: string]: unknown;
};

export function baseProduction(status: string): MockProduction {
  return {
    production_id: PID,
    title: "Paper Boat",
    status,
    tier: "short",
    target_runtime_s: 75,
    cost_estimate_usd: status === "draft" ? null : 12.5,
    cost_cap_usd: status === "draft" ? null : 20,
    cost_actual_usd: status === "in_review" ? 9 : 0,
    cost_remaining_usd: null,
    updated_at: "2026-12-20T10:00:00.000Z",
    brief: { logline: "A paper boat crosses a rainy city.", content_type: "narrative", platforms: ["tiktok"] },
    metadata: {},
    scenes: [],
  };
}

const SCENES = [
  {
    id: "sc1",
    title: "Rain",
    shots: [
      {
        id: "s1",
        scene_id: "sc1",
        description: "The boat on a gutter stream",
        duration_s: 4,
        status: "planned",
        dialogue: "",
        characters: [],
        metadata: {},
      },
    ],
  },
];

const TAKE = {
  asset_id: "asset-1",
  kind: "video",
  role: "take",
  shot_id: "s1",
  uri: "s3://media/take.mp4",
  mime_type: "video/mp4",
  duration_s: 4,
  provider: "gemini",
  model: "veo",
  cost_usd: 1.5,
  created_at: "2026-12-20T10:00:00.000Z",
};

const MASTER = {
  asset_id: "m1",
  role: "master",
  duration_s: 4,
  width: 1080,
  height: 1920,
  created_at: "2026-12-20T11:00:00Z",
  metadata: { revision: 1, measurements: { integrated_lufs: -14 }, shots: ["s1"], shot_seconds: [4] },
};

const QUESTION = {
  id: "audience",
  question: "Who is it for?",
  options: ["Families", "Young adults"],
  recommended_default: "Families",
  impact: "Sets the pace.",
};

/** Answers the page as the studio would, and remembers what was sent. */
export async function filmStudio(page: Page) {
  let production = baseProduction("draft");
  let failNextTurn = false;
  const posted: { path: string; body: unknown }[] = [];
  const locked = () => production.status !== "draft";

  const answers: Record<string, Answer> = {
    "GET /v1/productions": () => ({ productions: [production] }),
    "POST /v1/productions": () => new Reply(201, production),
    "GET /v1/studio/spend": {
      period: "2026-12",
      settled_usd: 4,
      reserved_usd: 1,
      settled_jobs: 2,
      open_jobs: 1,
      monthly_cap_usd: 100,
      remaining_usd: 95,
    },
    [`GET ${FILM}`]: () => production,
    [`GET ${FILM}/status-sheet`]: () => ({
      production_id: PID,
      title: "Paper Boat",
      stage: locked() ? "The brief is locked; script and planning" : "The brief is being written",
      decided: locked() ? ["Client: brief locked with a spend cap of $20.00"] : [],
      done: [],
      open: locked() ? [{ by: "Script Editor", note: "The ending needs a clear last image" }] : [],
      next: [locked() ? "Write the script" : "Finish the brief, clear the rights check, then the client locks it"],
    }),
    [`GET ${FILM}/assets`]: () => ({ assets: locked() ? [TAKE] : [] }),
    [`POST ${FILM}/producer`]: (request) => {
      const { message, answers: given } = request.postDataJSON() as { message: string; answers: Record<string, string> };
      if (failNextTurn) {
        failNextTurn = false;
        return refusal(503, "The Producer is busy.");
      }
      const saved = (production.metadata.producer as { chat: unknown[] } | undefined)?.chat ?? [];
      const answered = Boolean(given.audience);
      const reply = answered ? "Families it is. The brief is ready to lock." : "Lovely. Two of these are easy.";
      const questions = answered ? [] : [QUESTION];
      const issues = answered ? [] : ["The audience is still open."];
      production = {
        ...production,
        brief: { ...production.brief, tone: "warm", ...given },
        metadata: {
          ...production.metadata,
          producer: {
            chat: [...saved, { role: "user", content: message }, { role: "producer", content: reply }],
            questions,
            issues,
            source: "model",
            estimate: { total_usd: 12.5, planned_shots: 9, runtime_s: 75 },
          },
        },
      };
      return { reply, questions, brief: production.brief, brief_issues: issues, source: "model" };
    },
    [`POST ${FILM}/rights-review`]: () => {
      const review = { clear: true, flags: [], phrase_flags: [] };
      production = { ...production, metadata: { ...production.metadata, rights_review: review } };
      return review;
    },
    [`POST ${FILM}/lock-brief`]: () => {
      production = { ...baseProduction("brief_locked"), metadata: production.metadata };
      return production;
    },
    [`POST ${FILM}/script`]: () => {
      production = { ...production, scenes: SCENES };
      return { status: "ready", storyboard: {}, estimate: { total_usd: 12.5 } };
    },
    [`POST ${FILM}/produce`]: () => {
      production = { ...production, status: "in_production" };
      return new Reply(202, { running: true, status: "in_production" });
    },
    [`GET ${FILM}/produce`]: () => ({
      production_id: PID,
      status: production.status,
      running: production.status === "in_production",
      pipeline: { status: production.status === "in_production" ? "shooting" : "ready_for_review" },
      qc: {},
      render: {},
    }),
    [`GET ${FILM}/masters`]: () => ({
      production_id: PID,
      status: production.status,
      revision: 1,
      reviews: production.status === "delivered" ? [{ decision: "approve", notes: "", by: "client", at: MASTER.created_at }] : [],
      masters: [MASTER],
    }),
    [`POST ${FILM}/review`]: () => {
      production = { ...production, status: "delivered" };
      return production;
    },
  };
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url().includes("/api/gateway/")) {
      posted.push({ path: new URL(request.url()).pathname.replace("/api/gateway", ""), body: request.postDataJSON() });
    }
  });
  await answerStudio(page, answers);
  return {
    posted,
    /** What runs on the film; null when nothing does. */
    setJob: (job: object | null) => void (production = { ...production, running_job: job }),
    failNextTurn: () => void (failNextTurn = true),
    /** The last clip is in and the cut is put together. */
    finishTheCut: () => void (production = { ...production, status: "in_review", cost_actual_usd: 9 }),
  };
}

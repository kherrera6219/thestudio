/** The page of one production with everything it asks for, for its tests. */
import { render, screen } from "@testing-library/react";

import ProductionDetailPage from "../../(shell)/productions/detail/page";
import { DialogProvider } from "../../components/dialog-provider";
import type { StudioFixPlan, StudioProductionDetail } from "../api-client";
import { AT, production, scene, shot } from "./fixtures";
import { refuse, serve } from "./gateway";
import { address } from "./navigation";

export const PATH = "/v1/productions/prod-1";

export function open(over: Partial<StudioProductionDetail>, routes: Parameters<typeof serve>[0] = {}) {
  address.search = "id=prod-1";
  const server = serve({
    [`GET ${PATH}`]: production(over),
    [`GET ${PATH}/assets`]: { assets: [] },
    [`POST ${PATH}/fix-plan`]: fixPlan(),
    [`GET ${PATH}/status-sheet`]: () => refuse(404, "none"),
    ...routes,
  });
  render(<ProductionDetailPage />, { wrapper: DialogProvider });
  return server;
}

/** What carrying on would film, as POST /fix-plan answers. */
export const fixPlan = (over: Partial<StudioFixPlan> = {}): StudioFixPlan => ({
  production_id: "prod-1",
  shots: [],
  reviews_usd: 0,
  finishing_usd: 0,
  total_usd: 0,
  left_usd: 10,
  monthly_left_usd: null,
  suggested_cap_usd: null,
  summary: "",
  between_shots: [],
  film_notes: [],
  compare_problem: "",
  draft: null,
  client_note: "",
  left_out: [],
  ...over,
});

/** How the run stands, as GET /produce answers. */
export const run = (over: object = {}) => ({
  production_id: "prod-1",
  status: "in_production",
  running: false,
  pipeline: { status: "shooting" },
  qc: {},
  render: {},
  ...over,
});

/** A slow step that runs, as the production shows it. */
export const step = (kind: string, text = "", over: object = {}) => ({
  kind,
  step: null,
  started_at: AT,
  stop_requested_at: null,
  stop_now: false,
  waiting_for: 0,
  progress: null,
  crew: [],
  asked: { text, picked: false },
  ...over,
});
export const started = (kind: string) => ({ production_id: "prod-1", kind, running: true, status: "started" });
export const broken = (
  kind: string,
  how: "failed" | "interrupted" | "stopped",
  { error = "", text = "", picked = false } = {},
) => ({ kind, how, error, at: AT, asked: { text, picked }, request_id: "k7f3-92qd-4m8x" });

export const scenes = [scene("scene-1", "The harbour", [shot("S1"), shot("S2")])];
export const button = (name: string | RegExp) => screen.findByRole("button", { name });
export const producer = () => screen.findByRole("region", { name: "Producer" });

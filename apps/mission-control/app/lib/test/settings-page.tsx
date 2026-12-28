/** The Settings page with everything it asks for, for its tests. */
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import SettingsPage from "../../(shell)/settings/page";
import { DialogProvider } from "../../components/dialog-provider";
import type { SettingsCheck, StudioBackups, StudioProviders, StudioUpkeep, UpkeepTask } from "../api-client";
import { AT } from "./fixtures";
import { refuse, serve } from "./gateway";

export const AGENT = "STUDIO-01-PRODUCER";
export const SLOT = `${AGENT}-API-KEY`;
/** What the person reads for them. */
export const KEY = "Producer key";
export const OTHER_KEY = "Director key";
export const OTHER = "STUDIO-02-DIRECTOR-API-KEY";

export const integrations = {
  agents: [
    { agent_id: AGENT, name: "Producer", llm_recommendation: { provider: "gemini", model: "gemini-4-carbon" } },
    { agent_id: "STUDIO-02-DIRECTOR", name: "Director", llm_recommendation: { provider: "gemini", model: "gemini-4-neon" } },
  ],
};

export const slot = (id: string, over: object = {}) => ({
  slot_id: id,
  provider: "gemini",
  model: "gemini-4-tiered",
  status: "set",
  last_rotated_at: AT,
  masked_preview: "****1234",
  expires_at: null,
  ttl_seconds: null,
  rotation_due: false,
  ...over,
});

export const providers = (over: Partial<StudioProviders> = {}): StudioProviders => ({
  provider: "gemini",
  models: { video: "omni" },
  unconfigured_kinds: [],
  key_in_environment: true,
  rates: { video_per_second: 0.4, voice_per_second: 0.002, music_per_item: 0, custom: 1 },
  terms: {},
  model_warnings: [],
  compare_takes: "",
  sfx_provider: null,
  video_providers: [],
  video_routes: {},
  video_terms: {},
  storage_policy: {} as StudioProviders["storage_policy"],
  ...over,
});

export const backups = (over: Partial<StudioBackups> = {}): StudioBackups => ({
  folder: "C:\\Backups",
  backups: [],
  job: null,
  ...over,
});

export const task = (name: UpkeepTask["task"], over: Partial<UpkeepTask> = {}): UpkeepTask => ({
  task: name, running: false, last_ok_at: null, error: null, failed_at: null, next_run_at: null, result: null, ...over,
});

export const upkeep = (over: Partial<StudioUpkeep> = {}): StudioUpkeep => ({
  on: true,
  waiting: false,
  tasks: [task("backup"), task("restore_test"), task("history")],
  media_cleanup: { enabled: false, days: 30 },
  ...over,
});

export const check = (over: Partial<SettingsCheck> = {}): SettingsCheck => ({
  environment: "desktop",
  strict: false,
  problems: [],
  switches: [{ name: "STUDIO_COLOR_MATCH", on: false, default: true, purpose: "Evens out colors.", owner: "render", ends: "2027-06-30" }],
  ...over,
});

export function settings(routes: Parameters<typeof serve>[0] = {}) {
  const server = serve({
    "GET /api/vault": { slots: [], problem: null },
    "GET /v1/operations/agent-integrations": integrations,
    "GET /v1/studio/providers": providers(),
    "GET /v1/studio/spend": () => refuse(500, null),
    "GET /v1/maintenance/backups": backups(),
    "GET /v1/maintenance/upkeep": upkeep(),
    "GET /v1/operations/settings": check(),
    "GET /api/settings": { problems: [] },
    ...routes,
  });
  render(
    <DialogProvider>
      <SettingsPage />
    </DialogProvider>,
  );
  return server;
}

/** The panel under one heading: each has buttons and messages of its own. */
export const panel = (title: string) => {
  const found = screen.getByRole("heading", { name: title }).closest<HTMLElement>(".panel");
  if (!found) throw new Error(`no panel ${title}`);
  return within(found);
};

export const keys = () => screen.findByRole("table", { name: /The key of every role/ });
export const row = async (name: string) => {
  const cell = await within(await keys()).findByRole("cell", { name });
  return within(cell.closest("tr")!);
};

export async function configure(name: string) {
  await userEvent.click((await row(name)).getByRole("button", { name: `Configure the ${name}` }));
  return panel(`Configure: ${name}`);
}

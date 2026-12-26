import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DialogProvider } from "../../components/dialog-provider";
import type { BackupMirrorStatus, UpdateAction, UpdateStatus } from "../../lib/electron-bridge";
import type { MediaCleanupPreview, SettingsCheck, StudioBackup, StudioBackups, StudioProviders, StudioUpkeep, UpkeepTask } from "../../lib/api-client";
import { AT } from "../../lib/test/fixtures";
import { later, refuse, serve, unreachable } from "../../lib/test/gateway";
import { DataCarePanel } from "./data-care-panel";
import SettingsPage from "./page";

const AGENT = "STUDIO-01-PRODUCER";
const SLOT = `${AGENT}-API-KEY`;
const OTHER = "STUDIO-02-DIRECTOR-API-KEY";

const integrations = {
  agents: [
    { agent_id: AGENT, name: "Producer", llm_recommendation: { provider: "gemini", model: "gemini-4-carbon" } },
    { agent_id: "STUDIO-02-DIRECTOR", name: "Director", llm_recommendation: { provider: "gemini", model: "gemini-4-neon" } },
  ],
};

const slot = (id: string, over: object = {}) => ({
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

const providers = (over: Partial<StudioProviders> = {}): StudioProviders => ({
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

const backups = (over: Partial<StudioBackups> = {}): StudioBackups => ({
  folder: "C:\\Backups",
  backups: [],
  job: null,
  ...over,
});

const task = (name: UpkeepTask["task"], over: Partial<UpkeepTask> = {}): UpkeepTask => ({
  task: name, running: false, last_ok_at: null, error: null, failed_at: null, next_run_at: null, result: null, ...over,
});

const upkeep = (over: Partial<StudioUpkeep> = {}): StudioUpkeep => ({
  on: true,
  waiting: false,
  tasks: [task("backup"), task("restore_test"), task("history")],
  media_cleanup: { enabled: false, days: 30 },
  ...over,
});

const check = (over: Partial<SettingsCheck> = {}): SettingsCheck => ({
  environment: "desktop",
  strict: false,
  problems: [],
  switches: [{ name: "STUDIO_COLOR_MATCH", on: false, default: true, purpose: "Evens out colors.", owner: "render", ends: "2027-06-30" }],
  ...over,
});

function settings(routes: Parameters<typeof serve>[0] = {}) {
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
const panel = (title: string) => {
  const found = screen.getByRole("heading", { name: title }).closest<HTMLElement>(".panel");
  if (!found) throw new Error(`no panel ${title}`);
  return within(found);
};

const keys = () => screen.findByRole("table", { name: /Vault slots/ });
const row = async (id: string) => {
  const cell = await within(await keys()).findByRole("cell", { name: id });
  return within(cell.closest("tr")!);
};

async function configure(id: string) {
  await userEvent.click((await row(id)).getByRole("button", { name: "Configure" }));
  return panel(`Configure: ${id}`);
}

afterEach(() => vi.restoreAllMocks());

describe("API keys", () => {
  it("lists each role's key with its state, and never the key", async () => {
    settings({
      "GET /api/vault": {
        slots: [
          slot(SLOT),
          slot(OTHER, { status: "expiring", provider: "openai", model: "gpt-6.2-sol", expires_at: AT }),
          slot("XAI-API-KEY", { status: "expired", provider: "xai", model: "grok" }),
        ],
        problem: "One key was saved by another account.",
      },
    });
    expect(await (await row(SLOT)).findByRole("status", { name: "Set" })).toBeVisible();
    expect((await row(SLOT)).getByText("****1234")).toBeVisible();
    // A model the person picked for a role wins over the recommended one.
    expect((await row(OTHER)).getByText("gpt-6.2-sol")).toBeVisible();
    expect((await row(OTHER)).getByRole("status", { name: "Change soon" })).toBeVisible();
    expect((await row("XAI-API-KEY")).getByRole("status", { name: "Expired" })).toBeVisible();
    expect((await row("GITHUB-TOKEN")).getByRole("status", { name: "Missing" })).toBeVisible();
    expect(screen.getByText("Some saved keys can't be used")).toBeVisible();
    expect(screen.getByText("One key was saved by another account.")).toBeVisible();
  });

  it("filters by slot, provider or model", async () => {
    settings();
    await row(SLOT);
    await userEvent.type(screen.getByLabelText("Search vault slots"), "elevenlabs");
    expect(within(await keys()).getAllByRole("button", { name: "Configure" })).toHaveLength(1);
  });

  it("says it is checking, then why the keys can't be listed", async () => {
    const answer = later<unknown>();
    settings({ "GET /api/vault": () => answer.promise });
    expect((await row(SLOT)).getByRole("status", { name: "Checking…" })).toBeVisible();
    answer.answer(refuse(500, "The vault file is damaged"));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Vault metadata could not be loaded");
    expect(alert).toHaveTextContent("The vault file is damaged");
  });

  it("still lets the person set keys for every role when the studio is off", async () => {
    settings({ "GET /v1/operations/agent-integrations": unreachable });
    expect(await screen.findByText("Runtime offline")).toBeVisible();
    // The roster built into the console: 38 roles, xAI, ElevenLabs and GitHub.
    expect(within(await keys()).getAllByRole("button", { name: "Configure" })).toHaveLength(41);
  });

  it("does not call the studio offline when it only refuses the request", async () => {
    settings({ "GET /v1/operations/agent-integrations": () => refuse(403, "no") });
    await keys();
    await waitFor(() => expect(screen.getAllByRole("status", { name: "Missing" }).length).toBeGreaterThan(0));
    expect(screen.queryByText("Runtime offline")).not.toBeInTheDocument();
  });
});

describe("changing a key", () => {
  it("saves a key with the chosen model, then closes the form", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const server = settings({ "POST /api/vault": {} });
    await user.click((await row(SLOT)).getByRole("button", { name: "Configure" }));
    const form = panel(`Configure: ${SLOT}`);
    await user.selectOptions(form.getByLabelText("Model"), "gemini-4-neon");
    await user.type(form.getByLabelText("New secret"), " my-secret-key ");
    await user.click(form.getByRole("button", { name: "Save" }));
    expect(await form.findByText(`Saved ${SLOT}.`)).toBeVisible();
    expect(server.sent("POST /api/vault")).toEqual([
      { slot_id: SLOT, provider: "gemini", model: "gemini-4-neon", secret: "my-secret-key" },
    ]);
    expect(form.getByLabelText("New secret")).toHaveValue("");
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(screen.queryByRole("heading", { name: `Configure: ${SLOT}` })).not.toBeInTheDocument();
  });

  it("refuses a key that is too short, and says nothing is wrong with the list", async () => {
    const server = settings();
    const form = await configure("GITHUB-TOKEN");
    expect(form.queryByLabelText("Model")).not.toBeInTheDocument();
    await userEvent.type(form.getByLabelText("New secret"), "short");
    await userEvent.click(form.getByRole("button", { name: "Save" }));
    expect(form.getByRole("alert")).toHaveTextContent("Secret must contain at least 8 characters.");
    // The same message used to show above the list as "could not be loaded" too.
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    expect(server.sent("POST /api/vault")).toEqual([]);
  });

  it("changes only the model of a key that is already saved", async () => {
    const server = settings({ "GET /api/vault": { slots: [slot(SLOT)] }, "PATCH /api/vault": {} });
    await (await row(SLOT)).findByRole("status", { name: "Set" });
    const form = await configure(SLOT);
    await userEvent.selectOptions(form.getByLabelText("Model"), "claude-opus-5-5");
    await userEvent.click(form.getByRole("button", { name: "Save" }));
    expect(await form.findByText(`Updated model for ${SLOT}.`)).toBeVisible();
    expect(server.sent("PATCH /api/vault")).toEqual([
      { slot_id: SLOT, provider: "anthropic", model: "claude-opus-5-5" },
    ]);
    server.set("PATCH /api/vault", () => refuse(400, "The vault is read-only"));
    await userEvent.click(form.getByRole("button", { name: "Save" }));
    expect(await form.findByRole("alert")).toHaveTextContent("The vault is read-only");
  });

  it("gives one key to every role, and says how far it got when it stops", async () => {
    let saves = 0;
    const server = settings({
      "POST /api/vault": () => {
        saves += 1;
        return saves === 2 ? refuse(500, "Disk full") : {};
      },
    });
    const form = await configure(SLOT);
    await userEvent.type(form.getByLabelText("New secret"), "one-key-for-all");
    await userEvent.click(form.getByRole("checkbox", { name: "Apply this key to all 2 role slots" }));
    await userEvent.click(form.getByRole("button", { name: "Save" }));
    expect(await form.findByRole("alert")).toHaveTextContent(
      "Saved the key to 1 of 2 role slots, then stopped: Disk full. Save again to finish. Reference:",
    );
    await userEvent.click(form.getByRole("button", { name: "Save" }));
    expect(await form.findByText("Saved the key to 2 role slots.")).toBeVisible();
    expect(server.sent("POST /api/vault").at(-1)).toMatchObject({ slot_id: OTHER, model: "gemini-4-neon" });
  });

  it("does not carry the all-roles tick over to the next key", async () => {
    settings();
    const form = await configure(SLOT);
    await userEvent.click(form.getByRole("checkbox"));
    await userEvent.click(form.getByRole("button", { name: "Close" }));
    expect((await configure(OTHER)).getByRole("checkbox")).not.toBeChecked();
  });

  it("tests a key before saving it", async () => {
    const answer = later<unknown>();
    const server = settings({ "POST /api/vault/test": () => answer.promise });
    const form = await configure("XAI-API-KEY");
    await userEvent.type(form.getByLabelText("New secret"), "xai-aaaaaaaa");
    await userEvent.click(form.getByRole("button", { name: "Test" }));
    expect(form.getByRole("button", { name: "Saving…" })).toBeDisabled();
    answer.answer({ valid: true, reason: "accepted", live_checked: true });
    expect(await form.findByText("Valid: accepted (live provider check)")).toBeVisible();
    expect(server.sent("POST /api/vault/test")).toMatchObject([{ slot_id: "XAI-API-KEY", secret: "xai-aaaaaaaa" }]);
    server.set("POST /api/vault/test", { valid: false, reason: "wrong format" });
    await userEvent.click(form.getByRole("button", { name: "Test" }));
    expect(await form.findByText("Invalid: wrong format (format check only)")).toBeVisible();
    server.set("POST /api/vault/test", () => refuse(500, null));
    await userEvent.click(form.getByRole("button", { name: "Test" }));
    expect(await form.findByRole("alert")).toHaveTextContent("Service is temporarily unavailable.");
  });

  it("clears a key", async () => {
    const server = settings({ "DELETE /api/vault": () => refuse(400, "Unable to delete vault record.") });
    const form = await configure("GITHUB-TOKEN");
    await userEvent.click(form.getByRole("button", { name: "Clear" }));
    expect(await form.findByRole("alert")).toHaveTextContent("Unable to delete vault record.");
    server.set("DELETE /api/vault", { removed: true });
    await userEvent.click(form.getByRole("button", { name: "Clear" }));
    expect(await form.findByText("Cleared GITHUB-TOKEN.")).toBeVisible();
    expect(server.sent("DELETE /api/vault").at(-1)).toEqual({ slot_id: "GITHUB-TOKEN" });
  });
});

describe("main language model", () => {
  it("shows the model in use and changes it", async () => {
    const server = settings({
      "GET /api/vault": { slots: [slot("ACTIVE-LLM-ROUTE")] },
      "POST /api/vault": () => refuse(400, "The vault is locked"),
    });
    const model = panel("Main language model");
    expect(await model.findByRole("button", { name: /Gemini Tiered.*\(active\)/ })).toHaveAttribute("aria-pressed", "true");
    const claude = model.getByRole("button", { name: /Claude Tiered/ });
    await userEvent.click(claude);
    expect(await model.findByRole("alert")).toHaveTextContent("The vault is locked");
    server.set("POST /api/vault", {});
    await userEvent.click(claude);
    expect(await model.findByText(/^Primary provider set to Claude Tiered/)).toBeVisible();
    expect(server.sent("POST /api/vault").at(-1)).toMatchObject({
      slot_id: "ACTIVE-LLM-ROUTE",
      provider: "anthropic",
      model: "claude-tiered",
    });
  });
});

describe("media providers", () => {
  it("shows models, rates, terms and this month's spend", async () => {
    settings({
      "GET /v1/studio/providers": providers({
        unconfigured_kinds: ["music"],
        terms: {
          label: "Paid tier",
          commercial_use: "Allowed",
          checked_on: "2026-12-01",
          terms_url: "https://example.com/terms",
        },
      }),
      "GET /v1/studio/spend": {
        period: "2026-12",
        settled_usd: 5,
        reserved_usd: 1,
        open_jobs: 2,
        monthly_cap_usd: 50,
        remaining_usd: 44,
      },
    });
    const media = panel("Media providers");
    expect(await media.findByRole("status", { name: "Key set on the server" })).toBeVisible();
    for (const words of ["omni", "$0.40", "$0.002", "music"]) expect(media.getByText(words)).toBeVisible();
    expect(media.queryByText("Music, each piece")).not.toBeInTheDocument();
    expect(media.getByRole("link", { name: "Read the terms" })).toHaveAttribute("href", "https://example.com/terms");
    expect(media.getByText(/\$5.00 spent, \$1.00 held for 2 running jobs, cap \$50.00/)).toBeVisible();
  });

  it("warns about mistakes in the storage settings and about retired models", async () => {
    settings({
      "GET /v1/studio/providers": providers({
        key_in_environment: false,
        model_warnings: ["veo-1 was shut down."],
        storage_policy: {
          limits_mb: {},
          retention_days: 14,
          problems: ["'retention_day' is not a setting", "video_mb must be a number"],
        },
      }),
    });
    expect(await screen.findByText("The storage settings have a mistake")).toBeVisible();
    expect(
      screen.getByText(
        "Media cleanup deletes nothing until this is fixed. 'retention_day' is not a setting. video_mb must be a number.",
      ),
    ).toBeVisible();
    expect(screen.getByText("veo-1 was shut down.")).toBeVisible();
    expect(screen.getByRole("status", { name: "Key comes from the vault" })).toBeVisible();
  });

  it("says when they can't be read", async () => {
    settings({ "GET /v1/studio/providers": () => refuse(503, "Starting up") });
    expect(await screen.findByText("Media providers are unavailable")).toBeVisible();
    expect(screen.getByText(/^Starting up\. Reference: \S+$/)).toBeVisible();
  });
});

describe("backups", () => {
  const saved = (over: Partial<StudioBackup> = {}): StudioBackup => ({
    name: "studio-1",
    kind: "manual",
    created_at: AT,
    with_media: true,
    productions: 1,
    media_files: 3,
    bytes: 1_400_000_000,
    added_bytes: 1_400_000_000,
    ...over,
  });

  it("makes a backup and shows when it is ready", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const running = { kind: "backup", status: "running", error: null, result: null, request_id: "" } as const;
    const server = settings({
      "POST /v1/maintenance/backup": () => {
        server.set("GET /v1/maintenance/backups", backups({ job: running }));
        return running;
      },
    });
    const box = panel("Backups");
    expect(await box.findByText("C:\\Backups")).toBeVisible();
    await user.click(box.getByRole("button", { name: "Back up now" }));
    expect(await box.findByText(/Keep the studio running/)).toBeVisible();
    expect(box.getByRole("button", { name: "Backing up…" })).toBeDisabled();
    server.set(
      "GET /v1/maintenance/backups",
      backups({ job: { ...running, status: "finished" }, backups: [saved()] }),
    );
    await act(() => vi.advanceTimersByTimeAsync(3_000));
    expect(await box.findByText("The backup is ready")).toBeVisible();
    expect(box.getByRole("cell", { name: "1 production, 3 media files, made by you" })).toBeVisible();
    expect(box.getByRole("cell", { name: "1.4 GB" })).toBeVisible();
  });

  it("restores only after the person agrees", async () => {
    const list = backups({
      backups: [
        saved({ name: "studio-before-update-9", kind: "before_update", with_media: false, productions: 2 }),
        saved({ name: "studio-before-restore-8", kind: "before_restore", with_media: false, media_files: 1 }),
      ],
    });
    const server = settings({
      "GET /v1/maintenance/backups": list,
      "POST /v1/maintenance/restore": () => {
        server.set("GET /v1/maintenance/backups", {
          ...list,
          job: { kind: "restore", status: "failed", error: "The file is damaged", request_id: "k7f3-92qd-4m8x" },
        });
        return {};
      },
    });
    const box = panel("Backups");
    expect(await box.findByText("2 productions, saved before an update, without media")).toBeVisible();
    expect(box.getByText("1 production, saved before a restore, without media")).toBeVisible();
    const [restore] = box.getAllByRole("button", { name: /^Restore the backup of/ });
    await userEvent.click(restore);
    const dialog = screen.getByRole("dialog", { name: "Restore this backup?" });
    expect(dialog).toHaveTextContent("Money already spent stays counted.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(server.sent("POST /v1/maintenance/restore")).toEqual([]);

    await userEvent.click(restore);
    await userEvent.click(screen.getByRole("button", { name: "Restore" }));
    expect(await box.findByRole("alert")).toHaveTextContent("The restore did not workThe file is damaged. Reference: k7f3-92qd-4m8x");
    expect(server.sent("POST /v1/maintenance/restore")).toEqual([{ name: "studio-before-update-9" }]);
  });

  it("says when backups can't be listed or started", async () => {
    const server = settings({ "GET /v1/maintenance/backups": () => refuse(503, "No backup folder") });
    const box = panel("Backups");
    expect(await box.findByText(/^No backup folder\. Reference: \S+$/)).toBeVisible();
    server.set("GET /v1/maintenance/backups", backups());
    server.set("POST /v1/maintenance/backup", () => refuse(409, "A production is running"));
    await userEvent.click(box.getByRole("button", { name: "Back up now" }));
    expect(await box.findByRole("alert")).toHaveTextContent("It did not startA production is running");
    // The list loads again after a try. That used to wipe the reason away.
    expect(await box.findByText("C:\\Backups")).toBeVisible();
    expect(box.getByRole("alert")).toBeVisible();
  });
});

describe("backups that make themselves", () => {
  const hours = (count: number) => new Date(Date.now() + count * 3_600_000).toISOString();
  const daily = (age: number): StudioBackup => ({
    name: `studio-${age}`, kind: "scheduled", created_at: hours(-age), with_media: true,
    productions: 2, media_files: 40, bytes: 2_000_000_000, added_bytes: 30_000_000,
  });
  const facts = async () => within(await panel("Backups").findByLabelText("Backups at a glance"));

  it("shows a fresh, tested backup and when the next one is made", async () => {
    settings({
      "GET /v1/maintenance/backups": backups({ backups: [daily(3), daily(27)] }),
      "GET /v1/maintenance/upkeep": upkeep({
        tasks: [
          task("backup", { last_ok_at: hours(-3), next_run_at: hours(19) }),
          task("restore_test", { last_ok_at: hours(-50), result: { rows: 1234, media_checked: 25, media_files: 40 } }),
        ],
      }),
    });
    const shown = await facts();
    expect(shown.getByText("Up to date")).toBeVisible();
    expect(shown.getByText(/\(3 hours ago\)/)).toBeVisible();
    expect(shown.getByText("Passed")).toBeVisible();
    expect(shown.getByText(/^Restore tested on .*1,234 records came back, and 25 of 40 media files/)).toBeVisible();
    expect(shown.getByText(/^After .* no film is being made\.$/)).toBeVisible();
    const box = panel("Backups");
    expect(box.getAllByText("2 productions, 40 media files, daily backup")).toHaveLength(2);
    expect(box.getAllByText("2.0 GB, 30.0 MB of it new")).toHaveLength(2);
    // Work that ended before the page was opened is not news.
    expect(box.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows an old backup, a failed test and what is tried again", async () => {
    settings({
      "GET /v1/maintenance/backups": backups({ backups: [daily(50)], job: { kind: "backup", status: "finished", error: null, result: null, request_id: "" } }),
      "GET /v1/maintenance/upkeep": upkeep({
        waiting: true,
        tasks: [
          task("backup", { error: "not enough disk space", failed_at: hours(-1), next_run_at: hours(-0.1) }),
          task("restore_test", { error: "a media file is damaged", failed_at: hours(-2), next_run_at: hours(1) }),
        ],
      }),
    });
    const shown = await facts();
    expect(shown.getByText("Older than a day")).toBeVisible();
    expect(shown.getByText(/\(2 days ago\)/)).toBeVisible();
    expect(shown.getByText("Failed")).toBeVisible();
    expect(shown.getByText("As soon as the film that is being made now is done.")).toBeVisible();
    const box = panel("Backups");
    expect(box.getByText("The daily backup did not work")).toBeVisible();
    expect(box.getByText(/a media file is damaged The studio tries again by itself after/)).toBeVisible();
    expect(box.queryByText("The backup is ready")).not.toBeInTheDocument();
  });

  it("tests the newest backup when asked", async () => {
    const server = settings({
      "GET /v1/maintenance/backups": backups({ backups: [daily(3)] }),
      "POST /v1/maintenance/restore-test": () => {
        server.set("GET /v1/maintenance/backups", backups({
          backups: [daily(3)], job: { kind: "restore_test", status: "finished", error: null, result: null, request_id: "" },
        }));
        return {};
      },
    });
    await userEvent.click((await facts()).getByRole("button", { name: "Test now" }));
    expect(await panel("Backups").findByText("The restore test passed")).toBeVisible();
  });

  it("still lists the backups when the schedule can't be read, or is off", async () => {
    const server = settings({
      "GET /v1/maintenance/backups": backups({ backups: [] }),
      "GET /v1/maintenance/upkeep": upkeep({ on: false }),
    });
    const shown = await facts();
    expect(shown.getByText("None yet")).toBeVisible();
    expect(shown.getByText(/^Off\. STUDIO_UPKEEP/)).toBeVisible();
    expect(shown.getByRole("button", { name: "Test now" })).toBeDisabled();
    server.set("GET /v1/maintenance/upkeep", () => refuse(503, "no"));
    server.set("POST /v1/maintenance/backup", {});
    await userEvent.click(panel("Backups").getByRole("button", { name: "Back up now" }));
    await waitFor(() => expect(shown.queryByText("Restore test")).not.toBeInTheDocument());
    expect(shown.getByText("Last backup")).toBeVisible();
  });
});

describe("updates", () => {
  const status = (over: Partial<UpdateStatus> = {}): UpdateStatus => ({
    check: true, checkedAt: AT, state: "current", version: "2.4.0", release: true, newVersion: null, canInstall: false,
    progress: null, error: null, ...over,
  });
  const desktop = (answers: Partial<Record<UpdateAction, () => Promise<UpdateStatus>>>) => {
    const update = vi.fn((action: UpdateAction) => (answers[action] ?? answers.status!)());
    window.electronAPI = { update, secondCopy: async () => null } as unknown as typeof window.electronAPI;
    settings();
    return { update, box: panel("Updates") };
  };
  afterEach(() => { delete window.electronAPI; });

  it("leaves updates to the desktop app in a browser", async () => {
    settings();
    expect(await panel("Updates").findByText(/The desktop app looks for updates/)).toBeVisible();
    expect(panel("Updates").queryByRole("button")).not.toBeInTheDocument();
  });

  it("goes from an update to its download and its installation, each on its own button", async () => {
    const found = { newVersion: "2.5.0", canInstall: true };
    const { update, box } = desktop({
      status: async () => status(),
      check: async () => status({ ...found, state: "available" }),
      download: async () => status({ ...found, state: "ready" }),
      install: async () => status({ ...found, state: "ready", error: "The installer did not start: no" }),
    });
    expect(await box.findByText("Up to date")).toBeVisible();
    await userEvent.click(box.getByRole("button", { name: "Check now" }));
    expect(await box.findByText(/asked again before it is installed/)).toBeVisible();
    await userEvent.click(box.getByRole("button", { name: "Download" }));
    await userEvent.click(await box.findByRole("button", { name: "Install" }));
    expect(await box.findByText(/The installer did not start/)).toBeVisible();
    expect(update.mock.calls.flat().filter((action) => action !== "status")).toEqual(["check", "download", "install"]);
  });

  it("only links to an update it cannot check, and can be switched off", async () => {
    const { update, box } = desktop({
      status: async () => status({ state: "available", newVersion: "2.5.0", release: false }),
      off: async () => status({ check: false }),
    });
    expect(await box.findByText(/cannot check whether it is genuine/)).toBeVisible();
    expect(box.getByText(/Built on a PC from source/)).toBeVisible();
    expect(box.queryByRole("button", { name: "Download" })).not.toBeInTheDocument();
    await userEvent.click(box.getByRole("button", { name: "See what is new" }));
    expect(update).toHaveBeenCalledWith("page");
    await userEvent.click(box.getByRole("checkbox", { name: "Look for a new version once a day" }));
    await waitFor(() => expect(box.getByRole("checkbox")).not.toBeChecked());
  });
});

describe("the second copy", () => {
  const status = (over: Partial<BackupMirrorStatus> = {}): BackupMirrorStatus => ({
    folder: null, state: "none", lastOkAt: null, newestAt: null, error: null, overdueDays: 0, declined: false,
    copies: 0, onlyThere: 0, broughtBack: null, progress: null, ...over,
  });
  const desktop = (answers: Record<string, () => Promise<BackupMirrorStatus>>) => {
    const secondCopy = vi.fn((action: string) => (answers[action] ?? answers.status)());
    window.electronAPI = { update: async () => null, secondCopy } as unknown as typeof window.electronAPI;
    settings();
    return secondCopy;
  };
  afterEach(() => { delete window.electronAPI; });

  it("says in a browser that the desktop app does this", async () => {
    settings();
    expect(await panel("Backups").findByText(/In a browser this is not available/)).toBeVisible();
  });

  it("offers a place, politely, until the person wants none", async () => {
    const secondCopy = desktop({
      status: async () => status({ overdueDays: 9 }),
      decline: async () => status({ overdueDays: 9, declined: true }),
      choose: async () => { throw new Error("Error invoking remote method 'backup:second-copy': Error: The backups are already in that folder."); },
    });
    const box = panel("Backups");
    expect(await box.findByText("A second copy keeps your films safe if this PC fails")).toBeVisible();
    await userEvent.click(box.getByRole("button", { name: "Choose a place" }));
    expect(await box.findByRole("alert")).toHaveTextContent("That did not workThe backups are already in that folder.");
    await userEvent.click(box.getByRole("button", { name: "No, thanks" }));
    await waitFor(() => expect(box.queryByText(/keeps your films safe/)).not.toBeInTheDocument());
    expect(box.getByText("Not set up")).toBeVisible();
    expect(secondCopy.mock.calls.flat()).toEqual(expect.arrayContaining(["status", "choose", "decline"]));
  });

  it("warns when the drive has been away for a week", async () => {
    desktop({ status: async () => status({ folder: "E:\\theStudio backups", state: "away", overdueDays: 8, lastOkAt: AT }) });
    const box = panel("Backups");
    expect(await box.findByText("No second copy for 8 days")).toBeVisible();
    expect(box.getByText("Plug in the drive, or choose another place.")).toBeVisible();
    expect(box.getByRole("button", { name: "Copy now" })).toBeDisabled();
  });

  it("copies, says what failed, and stops only after a yes", async () => {
    const good = status({ folder: "E:\\x", state: "ok", copies: 1, lastOkAt: AT });
    const secondCopy = desktop({
      status: async () => good,
      copy: async () => ({ ...good, state: "failed", error: "The drive is full." }),
      forget: async () => status({ declined: true }),
    });
    const box = panel("Backups");
    expect(await box.findByText(/^1 backup there\. The last copy was finished on/)).toBeVisible();
    await userEvent.click(box.getByRole("button", { name: "Copy now" }));
    expect(await box.findByRole("alert")).toHaveTextContent("The drive is full.");
    await userEvent.click(box.getByRole("button", { name: "Stop" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(secondCopy).not.toHaveBeenCalledWith("forget");
    await userEvent.click(box.getByRole("button", { name: "Stop" }));
    await userEvent.click(screen.getByRole("button", { name: "Stop copying" }));
    expect(await box.findByText("Not set up")).toBeVisible();
  });

  it("brings backups to a new PC, and shows them in the list", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const there = status({ folder: "E:\\x", state: "ok", copies: 2, onlyThere: 2 });
    let now = there;
    desktop({
      status: async () => now,
      bring_back: async () => { now = { ...there, state: "bringing_back", progress: 0.42 }; return now; },
    });
    const box = panel("Backups");
    await user.click(await box.findByRole("button", { name: "Bring 2 backups to this PC" }));
    expect(await box.findByText(/being copied to this PC\. 42% done\./)).toBeVisible();
    now = { ...there, onlyThere: 0, broughtBack: 2 };
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(await box.findByText("2 backups copied to this PC")).toBeVisible();
  });
});

describe("cleaning up finished films", () => {
  const list = (over: Partial<MediaCleanupPreview> = {}): MediaCleanupPreview => ({
    days: 30,
    films: [{
      production_id: "p1", title: "Paper Boat", delivered_at: AT, bytes: 5_000_000,
      files: [{ asset_id: "asset-9", kind: "video", shot_id: "s1", reason: "take not used in the cut", bytes: 5_000_000 }],
    }],
    files: 1, bytes: 5_000_000, problems: [], ...over,
  });
  const preview = "GET /v1/maintenance/media-cleanup";
  const choose = "POST /v1/maintenance/media-cleanup";

  it("is off, shows what it would delete, and starts only after a yes", async () => {
    const server = settings({ [preview]: list(), [choose]: {} });
    const box = panel("Finished films");
    const toggle = await box.findByRole("switch", { name: "Clean up finished films automatically" });
    expect(toggle).not.toBeChecked();
    await userEvent.click(box.getByRole("button", { name: "Show what would be deleted" }));
    expect(await box.findByRole("cell", { name: /video, shot s1 asset-9/ })).toBeVisible();
    expect(box.getByText(/^1 file, 5\.0 MB\. Exactly these/)).toBeVisible();

    await userEvent.click(toggle);
    const dialog = await screen.findByRole("dialog", { name: "Clean up finished films by itself?" });
    expect(dialog).toHaveTextContent("Today that is 1 file (5.0 MB).");
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(server.sent(choose)).toEqual([]);
    server.set("GET /v1/maintenance/upkeep", upkeep({
      media_cleanup: { enabled: true, days: 30 }, tasks: [task("media_cleanup", { next_run_at: AT })],
    }));
    await userEvent.click(toggle);
    await userEvent.click(await screen.findByRole("button", { name: "Switch on" }));
    await waitFor(() => expect(toggle).toBeChecked());
    expect(server.sent(choose)).toEqual([{ enabled: true, days: 30 }]);
    expect(box.getByText(/Nothing has been deleted yet\. The next one runs after/)).toBeVisible();
    await userEvent.click(toggle);
    expect(server.sent(choose).at(-1)).toEqual({ enabled: false, days: 30 });
  });

  it("never shows a list for another number of days", async () => {
    settings({ [preview]: ({ query }) => list({ days: Number(query.get("days")) }) });
    const box = panel("Finished films");
    const days = await box.findByRole("textbox", { name: "Days after delivery" });
    await userEvent.click(box.getByRole("button", { name: "Show what would be deleted" }));
    expect(await box.findByRole("table")).toBeVisible();
    await userEvent.clear(days);
    await userEvent.type(days, "7");
    expect(box.queryByRole("table")).not.toBeInTheDocument();
    await userEvent.clear(days);
    expect(box.getByRole("alert")).toHaveTextContent("Enter a whole number");
    expect(box.getByRole("switch")).toBeDisabled();
  });

  it("says when there is nothing, and when nothing may be deleted", async () => {
    const server = settings({ [preview]: list({ films: [], files: 0, bytes: 0 }) });
    const box = panel("Finished films");
    await userEvent.click(await box.findByRole("button", { name: "Show what would be deleted" }));
    expect(await box.findByText("Nothing to delete")).toBeVisible();
    server.set(preview, list({ problems: ["retention_days is wrong"] }));
    await userEvent.click(box.getByRole("button", { name: "Show what would be deleted" }));
    expect(await box.findByText("The storage settings have a mistake")).toBeVisible();
    server.set(preview, () => refuse(502, "The studio is away"));
    await userEvent.click(box.getByRole("button", { name: "Show what would be deleted" }));
    expect(await box.findByRole("alert")).toHaveTextContent("The studio is away");
  });
});

describe("look and maintenance", () => {
  it("keeps the chosen color mode", async () => {
    settings();
    const modes = within(screen.getByRole("group", { name: "Color mode" }));
    expect(modes.getByRole("button", { name: "Dark" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(modes.getByRole("button", { name: "Light" }));
    expect(modes.getByRole("button", { name: "Light" })).toHaveAttribute("aria-pressed", "true");
    expect(document.documentElement.dataset.theme).toBe("light");
    await userEvent.click(modes.getByRole("button", { name: "Dark" }));
    expect(document.documentElement.dataset.theme).toBeUndefined();
    expect(window.localStorage.getItem("studio-theme")).toBe("dark");
  });

  it("saves a report for support from the browser, or says why not", async () => {
    const files: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      files.push(this.download);
    });
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => undefined }));
    const server = settings({ "POST /v1/maintenance/diagnostics": { name: "report-1" } });
    const box = panel("Support file");
    expect(screen.queryByRole("heading", { name: "Windows notifications" })).not.toBeInTheDocument();
    expect(box.getByText(/sent nowhere/)).toBeVisible();
    await userEvent.click(box.getByRole("button", { name: "Make a support file" }));
    expect(await box.findByText("report-1.json")).toBeVisible();
    expect(files).toEqual(["report-1.json"]);
    server.set("POST /v1/maintenance/diagnostics", () => refuse(500, null));
    await userEvent.click(box.getByRole("button", { name: "Make a support file" }));
    expect(await box.findByRole("alert")).toHaveTextContent("Service is temporarily unavailable.");
  });

  it("offers more in the desktop app", async () => {
    const openArtifactDir = vi.fn(async () => undefined);
    const makeSupportFile = vi.fn(async () => ({
      path: "C:\\Downloads\\theStudio support.zip",
      contents: [
        { name: "versions.json", about: "The versions", missing: null },
        { name: "health.json", about: "The health checks", missing: "The studio's services did not answer." },
      ],
    }));
    let told = true;
    const notificationsEnabled = vi.fn(async (wanted?: boolean) => (told = wanted ?? told));
    window.electronAPI = {
      update: async () => null,
      openArtifactDir,
      makeSupportFile,
      notificationsEnabled,
    } as unknown as typeof window.electronAPI;
    settings({ "GET /v1/maintenance/backups": backups({ backups: [saved()] }) });
    await userEvent.click(await screen.findByRole("button", { name: "Open the backup folder" }));
    expect(openArtifactDir).toHaveBeenCalledWith("C:\\Backups");

    const box = panel("Support file");
    const make = box.getByRole("button", { name: "Make a support file" });
    await userEvent.click(make);
    expect(await box.findByText("C:\\Downloads\\theStudio support.zip")).toBeVisible();
    const parts = within(box.getByRole("list", { name: "In the support file" })).getAllByRole("listitem");
    expect(parts.map((part) => part.textContent)).toEqual([
      "versions.jsonThe versions.", "health.jsonNot in it. The studio's services did not answer.",
    ]);
    await userEvent.click(box.getByRole("button", { name: "Open the folder" }));
    expect(openArtifactDir).toHaveBeenLastCalledWith("C:\\Downloads\\theStudio support.zip");
    makeSupportFile.mockRejectedValueOnce(new Error("Error invoking remote method 'diagnostics:generate': Error: Disk full"));
    await userEvent.click(make);
    expect(await box.findByRole("alert")).toHaveTextContent(/Disk full$/);

    const choice = screen.getByRole("checkbox", { name: "Tell me about trouble" });
    expect(choice).toBeChecked();
    await userEvent.click(choice);
    expect(choice).not.toBeChecked();
    expect(notificationsEnabled).toHaveBeenLastCalledWith(false);
    notificationsEnabled.mockRejectedValueOnce("no");
    await userEvent.click(choice);
    expect(await panel("Windows notifications").findByRole("alert")).toHaveTextContent("That did not work.");
  });

  function saved(): StudioBackup {
    return {
      name: "s", kind: "manual", created_at: AT, with_media: true, productions: 1, media_files: 1, bytes: 10, added_bytes: 10,
    };
  }
});

describe("Your data", () => {
  it("names every provider with what it gets, and how to remove what is stored here", () => {
    render(<DataCarePanel title="Your data" />);
    const sent = within(screen.getByRole("list", { name: "Sent to AI providers" }));
    expect(sent.getAllByRole("heading").map((heading) => heading.textContent)).toEqual([
      "Google Gemini",
      "OpenAI",
      "Anthropic",
      "xAI (Grok Imagine)",
      "ElevenLabs",
      "Ollama",
    ]);
    expect(sent.getByText(/for 55 days/)).toBeVisible();
    expect(sent.getByRole("link", { name: "ElevenLabs's terms" })).toHaveAttribute("target", "_blank");
    const here = screen.getByRole("list", { name: "Stored on this PC" });
    expect(here).toHaveTextContent("Move to trash");
    expect(here).toHaveTextContent("does not bring back those you deleted for good");
  });
});

describe("settings check", () => {
  const found = async () => {
    await screen.findByRole("list", { name: "Temporary switches" });
    return panel("Settings check");
  };

  it("says when every setting is used as written, and shows the switches", async () => {
    settings();
    const shown = await found();
    expect(shown.getByText("Every setting is used as it is written.")).toBeVisible();
    expect(shown.getByText(/This is the desktop app on this PC\. It starts also with a value it can't use\./)).toBeVisible();
    expect(shown.getByRole("heading", { name: "STUDIO_COLOR_MATCH: off" })).toBeVisible();
    expect(shown.getByText("Normally on. Goes away after 2027-06-30.")).toBeVisible();
  });

  it("names each setting that is not, with what is used and who found it", async () => {
    const bytes = { name: "STUDIO_MAX_REQUEST_BYTES", value: "0", problem: "it must be 1 or more", used: "the default is used (2097152)" };
    settings({
      "GET /v1/operations/settings": check({
        environment: "development",
        problems: [{ ...bytes, services: ["orchestrator", "api-gateway"] }],
      }),
      "GET /api/settings": {
        problems: [
          { ...bytes, stops: true },
          { name: "STUDIO_TYPO", value: null, problem: "theStudio has no setting of this name", used: "it has no effect", stops: false },
        ],
      },
    });
    const items = within((await found()).getByRole("list", { name: "Settings that need a look" })).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent('STUDIO_MAX_REQUEST_BYTES is "0": it must be 1 or more. The default is used (2097152).');
    expect(items[0]).toHaveTextContent("Found by: orchestrator, api-gateway, console");
    expect(items[1]).toHaveTextContent("STUDIO_TYPO: theStudio has no setting of this name. It has no effect.");
    expect(screen.getByText(/From the next release a service does not start/)).toBeVisible();
  });

  it("says why it could not check", async () => {
    settings({ "GET /v1/operations/settings": () => refuse(500, "The gateway is restarting") });
    expect(await screen.findByText(/^The gateway is restarting\. Reference: \S+$/)).toBeVisible();
  });
});

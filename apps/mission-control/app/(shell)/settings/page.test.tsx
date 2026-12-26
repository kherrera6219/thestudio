import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DialogProvider } from "../../components/dialog-provider";
import type { StudioBackups, StudioProviders } from "../../lib/api-client";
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
  ...over,
});

const backups = (over: Partial<StudioBackups> = {}): StudioBackups => ({
  folder: "C:\\Backups",
  backups: [],
  job: null,
  ...over,
});

function settings(routes: Parameters<typeof serve>[0] = {}) {
  const server = serve({
    "GET /api/vault": { slots: [], problem: null },
    "GET /v1/operations/agent-integrations": integrations,
    "GET /v1/studio/providers": providers(),
    "GET /v1/studio/spend": () => refuse(500, null),
    "GET /v1/maintenance/backups": backups(),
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
      "Saved the key to 1 of 2 role slots, then stopped: Disk full Save again to finish.",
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
    expect(screen.getByText("Starting up")).toBeVisible();
  });
});

describe("backups", () => {
  const saved = (over: object = {}) => ({
    name: "studio-1",
    created_at: AT,
    with_media: true,
    productions: 1,
    media_files: 3,
    bytes: 1_400_000_000,
    ...over,
  });

  it("makes a backup and shows when it is ready", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const running = { kind: "backup", status: "running", error: null } as const;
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
    expect(box.getByRole("cell", { name: "1 production, 3 media files" })).toBeVisible();
    expect(box.getByRole("cell", { name: "1.4 GB" })).toBeVisible();
  });

  it("restores only after the person agrees", async () => {
    const list = backups({
      backups: [
        saved({ name: "studio-before-update-9", with_media: false, productions: 2 }),
        saved({ name: "studio-before-restore-8", with_media: false, media_files: 1 }),
      ],
    });
    const server = settings({
      "GET /v1/maintenance/backups": list,
      "POST /v1/maintenance/restore": () => {
        server.set("GET /v1/maintenance/backups", {
          ...list,
          job: { kind: "restore", status: "failed", error: "The file is damaged" },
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
    expect(await box.findByRole("alert")).toHaveTextContent("The restore did not workThe file is damaged");
    expect(server.sent("POST /v1/maintenance/restore")).toEqual([{ name: "studio-before-update-9" }]);
  });

  it("says when backups can't be listed or started", async () => {
    const server = settings({ "GET /v1/maintenance/backups": () => refuse(503, "No backup folder") });
    const box = panel("Backups");
    expect(await box.findByText("No backup folder")).toBeVisible();
    server.set("GET /v1/maintenance/backups", backups());
    server.set("POST /v1/maintenance/backup", () => refuse(409, "A production is running"));
    await userEvent.click(box.getByRole("button", { name: "Back up now" }));
    expect(await box.findByRole("alert")).toHaveTextContent("It did not startA production is running");
    // The list loads again after a try. That used to wipe the reason away.
    expect(await box.findByText("C:\\Backups")).toBeVisible();
    expect(box.getByRole("alert")).toBeVisible();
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

  it("saves a diagnostic report, or says why not", async () => {
    const files: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      files.push(this.download);
    });
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => undefined }));
    const server = settings({ "POST /v1/maintenance/diagnostics": { name: "report-1" } });
    const box = panel("Maintenance");
    expect(box.queryByRole("button", { name: "Generate offline diagnostics" })).not.toBeInTheDocument();
    await userEvent.click(box.getByRole("button", { name: "Export diagnostic bundle" }));
    expect(await box.findByText("Saved report-1.json with your downloads.")).toBeVisible();
    expect(files).toEqual(["report-1.json"]);
    server.set("POST /v1/maintenance/diagnostics", () => refuse(500, null));
    await userEvent.click(box.getByRole("button", { name: "Export diagnostic bundle" }));
    expect(await box.findByRole("alert")).toHaveTextContent("Service is temporarily unavailable.");
  });

  it("offers more in the desktop app", async () => {
    const openArtifactDir = vi.fn(async () => undefined);
    const generateDiagnostics = vi.fn(async () => "C:\\Diagnostics");
    window.electronAPI = {
      getAppVersion: async () => "2.4.0",
      openArtifactDir,
      generateDiagnostics,
    } as unknown as typeof window.electronAPI;
    settings({ "GET /v1/maintenance/backups": backups({ backups: [saved()] }) });
    expect(await screen.findByText("2.4.0")).toBeVisible();
    await userEvent.click(await screen.findByRole("button", { name: "Open the backup folder" }));
    expect(openArtifactDir).toHaveBeenCalledWith("C:\\Backups");
    const offline = screen.getByRole("button", { name: "Generate offline diagnostics" });
    await userEvent.click(offline);
    expect(await screen.findByText("Offline diagnostics saved locally at: C:\\Diagnostics")).toBeVisible();
    generateDiagnostics.mockRejectedValueOnce(new Error("Disk full"));
    await userEvent.click(offline);
    expect(await panel("Maintenance").findByRole("alert")).toHaveTextContent("Disk full");
  });

  function saved() {
    return { name: "s", created_at: AT, with_media: true, productions: 1, media_files: 1, bytes: 10 };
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

import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AT } from "../../lib/test/fixtures";
import { later, refuse, unreachable } from "../../lib/test/gateway";
import { KEY, OTHER, OTHER_KEY, SLOT, configure, keys, panel, row, settings, slot } from "../../lib/test/settings-page";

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
    expect(await (await row(KEY)).findByText("Set")).toBeVisible();
    expect((await row(KEY)).getByText("****1234")).toBeVisible();
    // A model the person picked for a role wins over the recommended one.
    expect((await row(OTHER_KEY)).getByText("GPT-6.2 Sol")).toBeVisible();
    expect((await row(OTHER_KEY)).getByText("Change soon")).toBeVisible();
    expect((await row("xAI video key")).getByText("Expired")).toBeVisible();
    expect((await row("GitHub key")).getByText("Missing")).toBeVisible();
    expect(screen.getByText("Some saved keys can't be used")).toBeVisible();
    expect(screen.getByText("One key was saved by another account.")).toBeVisible();
  });

  it("finds a key by its name, provider or model", async () => {
    settings();
    await row(KEY);
    await userEvent.type(screen.getByLabelText("Find a key"), "elevenlabs");
    expect(within(await keys()).getAllByRole("button", { name: /^Configure/ })).toHaveLength(1);
  });

  it("says it is checking, then why the keys can't be listed", async () => {
    const answer = later<unknown>();
    settings({ "GET /api/vault": () => answer.promise });
    expect((await row(KEY)).getByText("Checking…")).toBeVisible();
    answer.answer(refuse(500, "The vault file is damaged"));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The list of keys could not be loaded");
    expect(alert).toHaveTextContent("The vault file is damaged");
  });

  it("still lets the person set keys for every role when the studio is off", async () => {
    settings({ "GET /v1/operations/agent-integrations": unreachable });
    expect(await screen.findByText("The studio is not running")).toBeVisible();
    // The roster built into the console: 38 roles, xAI, Seedance, ElevenLabs and GitHub.
    expect(within(await keys()).getAllByRole("button", { name: /^Configure/ })).toHaveLength(42);
  });

  it("does not call the studio offline when it only refuses the request", async () => {
    settings({ "GET /v1/operations/agent-integrations": () => refuse(403, "no") });
    await keys();
    await waitFor(() => expect(screen.getAllByText("Missing").length).toBeGreaterThan(0));
    expect(screen.queryByText("The studio is not running")).not.toBeInTheDocument();
  });
});

describe("changing a key", () => {
  it("saves a key with the chosen model, then closes the form", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const server = settings({ "POST /api/vault": {} });
    await user.click((await row(KEY)).getByRole("button", { name: /^Configure/ }));
    const form = panel(`Configure: ${KEY}`);
    await user.selectOptions(form.getByLabelText("Model"), "gemini-4-neon");
    await user.type(form.getByLabelText("New key"), " my-secret-key ");
    await user.click(form.getByRole("button", { name: "Save" }));
    expect(await form.findByText(`Saved the ${KEY}.`)).toBeVisible();
    expect(server.sent("POST /api/vault")).toEqual([
      { slot_id: SLOT, provider: "gemini", model: "gemini-4-neon", secret: "my-secret-key" },
    ]);
    expect(form.getByLabelText("New key")).toHaveValue("");
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(screen.queryByRole("heading", { name: `Configure: ${KEY}` })).not.toBeInTheDocument();
  });

  it("refuses a key that is too short, and says nothing is wrong with the list", async () => {
    const server = settings();
    const form = await configure("GitHub key");
    expect(form.queryByLabelText("Model")).not.toBeInTheDocument();
    await userEvent.type(form.getByLabelText("New key"), "short");
    await userEvent.click(form.getByRole("button", { name: "Save" }));
    expect(form.getByRole("alert")).toHaveTextContent("A key has at least 8 characters.");
    // The same message used to show above the list as "could not be loaded" too.
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    expect(server.sent("POST /api/vault")).toEqual([]);
  });

  it("changes only the model of a key that is already saved", async () => {
    const server = settings({ "GET /api/vault": { slots: [slot(SLOT)] }, "PATCH /api/vault": {} });
    await (await row(KEY)).findByText("Set");
    const form = await configure(KEY);
    await userEvent.selectOptions(form.getByLabelText("Model"), "claude-opus-5-5");
    await userEvent.click(form.getByRole("button", { name: "Save" }));
    expect(await form.findByText(`Changed the model of the ${KEY}.`)).toBeVisible();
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
    const form = await configure(KEY);
    await userEvent.type(form.getByLabelText("New key"), "one-key-for-all");
    await userEvent.click(form.getByRole("checkbox", { name: "Use this key for all 2 roles" }));
    await userEvent.click(form.getByRole("button", { name: "Save" }));
    expect(await form.findByRole("alert")).toHaveTextContent(
      "Saved the key for 1 of 2 roles, then stopped: Disk full. Save again to finish. Reference:",
    );
    await userEvent.click(form.getByRole("button", { name: "Save" }));
    expect(await form.findByText("Saved the key for 2 roles.")).toBeVisible();
    expect(server.sent("POST /api/vault").at(-1)).toMatchObject({ slot_id: OTHER, model: "gemini-4-neon" });
  });

  it("does not carry the all-roles tick over to the next key", async () => {
    settings();
    const form = await configure(KEY);
    await userEvent.click(form.getByRole("checkbox"));
    await userEvent.click(form.getByRole("button", { name: "Close" }));
    expect((await configure(OTHER_KEY)).getByRole("checkbox")).not.toBeChecked();
  });

  it("tests a key before saving it", async () => {
    const answer = later<unknown>();
    const server = settings({ "POST /api/vault/test": () => answer.promise });
    const form = await configure("xAI video key");
    await userEvent.type(form.getByLabelText("New key"), "xai-aaaaaaaa");
    await userEvent.click(form.getByRole("button", { name: "Test" }));
    expect(form.getByRole("button", { name: "Saving…" })).toBeDisabled();
    answer.answer({ valid: true, reason: "accepted", live_checked: true });
    expect(await form.findByText("Valid: accepted (asked the provider)")).toBeVisible();
    expect(server.sent("POST /api/vault/test")).toMatchObject([{ slot_id: "XAI-API-KEY", secret: "xai-aaaaaaaa" }]);
    server.set("POST /api/vault/test", { valid: false, reason: "wrong format" });
    await userEvent.click(form.getByRole("button", { name: "Test" }));
    expect(await form.findByText("Invalid: wrong format (looked only at its form)")).toBeVisible();
    server.set("POST /api/vault/test", () => refuse(500, null));
    await userEvent.click(form.getByRole("button", { name: "Test" }));
    expect(await form.findByRole("alert")).toHaveTextContent("Service is temporarily unavailable.");
  });

  it("clears a key", async () => {
    const server = settings({ "DELETE /api/vault": () => refuse(400, "Unable to delete vault record.") });
    const form = await configure("GitHub key");
    await userEvent.click(form.getByRole("button", { name: "Clear" }));
    expect(await form.findByRole("alert")).toHaveTextContent("Unable to delete vault record.");
    server.set("DELETE /api/vault", { removed: true });
    await userEvent.click(form.getByRole("button", { name: "Clear" }));
    expect(await form.findByText("Cleared the GitHub key.")).toBeVisible();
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
    expect(await model.findByText(/^The main language model is now Claude Tiered/)).toBeVisible();
    expect(server.sent("POST /api/vault").at(-1)).toMatchObject({
      slot_id: "ACTIVE-LLM-ROUTE",
      provider: "anthropic",
      model: "claude-tiered",
    });
  });
});

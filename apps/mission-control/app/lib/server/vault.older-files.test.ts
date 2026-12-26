import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import fixture from "./fixtures/vault-files.json";

type VaultModule = typeof import("./vault");

/** The fixture with each authTag whole again, as the older version wrote it. */
const written = JSON.parse(JSON.stringify(fixture), (key, value: unknown) =>
  key === "authTag" && Array.isArray(value) ? value.join("") : value,
) as WholeTags<typeof fixture>;
type WholeTags<T> = { [K in keyof T]: K extends "authTag" ? string : T[K] extends object ? WholeTags<T[K]> : T[K] };

let home: string;

async function restart(): Promise<VaultModule> {
  vi.resetModules();
  return import("./vault");
}

/** All that a vault gives the rest of the console. */
async function opened(vault: VaultModule) {
  const slots = await vault.listVaultSlots();
  const secrets: Record<string, string | null> = {};
  for (const { slot_id } of slots) secrets[slot_id] = await vault.getVaultSecret(slot_id);
  const context = await vault.getMissionVaultContext();
  // As JSON, like the file: a model that is not there is left out.
  return JSON.parse(JSON.stringify({ slots, secrets, context, problem: await vault.vaultProblem() }));
}

function save(file: string, content: unknown): string {
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(file, JSON.stringify(content, null, 2));
  return file;
}

/** The file as releases before the present model names wrote it. */
function olderFile() {
  const entries = structuredClone(written.local.entries) as Record<string, { model?: string }>;
  delete entries["OPENAI-API-KEY"];
  for (const [slot, model] of Object.entries(written.olderNames)) entries[slot].model = model;
  return { version: 1, entries };
}

describe("a key vault written before vault.ts was split", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date(written.now) });
    home = mkdtempSync(join(tmpdir(), "vault-written-"));
    vi.stubEnv("HOME", home);
    vi.stubEnv("USERPROFILE", home);
    vi.stubEnv("MISSION_CONTROL_ADMIN_KEY", written.adminKey);
    vi.stubEnv("VAULT_DATA_PATH", "");
    vi.spyOn(console, "error").mockImplementation(() => undefined);
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    rmSync(home, { recursive: true });
  });

  it("opens from the studio's own file, and stays whole after a change", async () => {
    const file = save(join(home, ".thestudio", "vault.json"), written.local);
    expect(await opened(await restart())).toEqual(written.opened.local);

    await (await restart()).upsertVaultSlot("XAI-API-KEY", "xai", "a new word");
    const after = JSON.parse(readFileSync(file, "utf8"));
    expect(Object.keys(after.entries).sort()).toEqual(Object.keys(written.local.entries).sort());
    // Locked with another admin key: kept as it was.
    expect(after.entries["OPENAI-API-KEY"]).toEqual(written.local.entries["OPENAI-API-KEY"]);
    // The same shape, so that the version before opens it too.
    for (const [slot, entry] of Object.entries(written.local.entries)) {
      expect(Object.keys(after.entries[slot]).sort()).toEqual(Object.keys(entry).sort());
      expect(Object.keys(after.entries[slot].secret)).toEqual(["iv", "authTag", "ciphertext"]);
    }
    expect(await (await restart()).getVaultSecret("GEMINI-API-KEY")).toBe("saved word one");
  });

  it("opens from the file named in VAULT_DATA_PATH", async () => {
    vi.stubEnv("VAULT_DATA_PATH", save(join(home, "elsewhere", "keys.json"), written.local));
    expect(await opened(await restart())).toEqual(written.opened.local);
  });

  it("opens from the file shared with theFactory", async () => {
    save(join(home, ".thefactory", "vault.json"), written.local);
    expect(await opened(await restart())).toEqual(written.opened.local);
  });

  it("opens with model names that were replaced since", async () => {
    save(join(home, ".thestudio", "vault.json"), olderFile());
    expect(await opened(await restart())).toEqual(written.opened.older);
  });

  it("opens from a HashiCorp Vault, and writes the same record", async () => {
    vi.stubEnv("VAULT_ADDR", "http://vault:8200");
    vi.stubEnv("VAULT_TOKEN", "test");
    const records = structuredClone(written.hashicorp) as Record<string, { data: Record<string, unknown> }>;
    vi.stubGlobal("fetch", async (input: string, init: RequestInit) => {
      const { pathname } = new URL(input);
      if (init.method === "LIST") {
        const keys = Object.keys(records).map((path) => decodeURIComponent(path.split("/").pop() ?? ""));
        return Response.json({ data: { keys } });
      }
      if (init.method === "POST") {
        records[pathname] = JSON.parse(String(init.body));
        return Response.json({});
      }
      return records[pathname] ? Response.json({ data: records[pathname] }) : new Response("{}", { status: 404 });
    });
    const vault = await restart();
    expect(await opened(vault)).toEqual(written.opened.hashicorp);

    await vault.upsertVaultSlot("GEMINI-API-KEY", "gemini", "saved word one", "gemini-4-tiered");
    expect(records).toEqual(written.hashicorp);
  });
});

describe("saved model names", () => {
  it.each([
    ["openai", "gpt-5.5", "gpt-6.1-terrea"],
    ["openai", "gpt-5.6", "gpt-6.1-terrea"],
    ["openai", "gpt-6.1-terra", "gpt-6.1-terra"],
    ["openai", "something-else", "gpt-6.1-terrea"],
    ["openai", "text-embedding-3-small", "text-embedding-3-small"],
    ["anthropic", "claude-opus-5.5", "claude-opus-5-5"],
    ["anthropic", "claude-fable-5-2", "claude-fable-5-2"],
    ["anthropic", "", "claude-opus-5-5"],
    ["gemini", "gemini-4-helium", "gemini-helium"],
    ["gemini", "gemini-3.7-flash", "gemini-4-tiered"],
    ["gemini", "gemini-4-argon", "gemini-4-tiered"],
    ["gemini", " gemini-4-neon ", "gemini-4-neon"],
    ["xai", "unknown", undefined],
    // A name says more than the provider beside it.
    ["xai", "gpt-6-luna", "gpt-6-luna"],
  ])("%s %s is read as %s", async (provider, saved, read) => {
    vi.stubEnv("MISSION_CONTROL_ADMIN_KEY", "");
    const vault = await restart();
    expect((await vault.upsertVaultSlot("A-SLOT", provider, "a word", saved)).model).toBe(read);
    vi.unstubAllEnvs();
  });
});

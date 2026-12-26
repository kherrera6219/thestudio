import fs from "fs";
import os from "os";
import path from "path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { KNOWN_PASSWORDS, isKnownPassword } from "../app/lib/settings-check";
import { generateEnvFile, upsertEnvValues } from "./env-generator";
import { parseEnvText } from "./factory-stack";
import { composeSecrets, protectSecrets, readBackendEnv, type SecretCipher } from "./secrets";
import { replaceKnownPasswords } from "./service-passwords";

const ROOT = path.join(__dirname, "..", "..", "..");
const TEMPLATE = path.join(ROOT, ".env.example");
const RANDOM = /^[0-9a-f]{64}$/;

const cipher: SecretCipher = {
  isAvailable: () => true,
  encrypt: (text) => Buffer.from(Buffer.from(text).toString("base64")),
  decrypt: (data) => Buffer.from(data.toString(), "base64").toString(),
};

let dir = "";
let envPath = "";
beforeEach(() => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), "studio-passwords-"));
  envPath = path.join(dir, "backend.env");
});
afterEach(() => {
  vi.restoreAllMocks();
  fs.rmSync(dir, { recursive: true, force: true });
});

const read = () => parseEnvText(fs.readFileSync(envPath, "utf-8"));

/** backend.env of an installation, without the settings that came in later versions. */
function installed(...missing: string[]): void {
  generateEnvFile({ templatePath: TEMPLATE, outputEnvPath: envPath, llmKeys: {} });
  const lines = fs.readFileSync(envPath, "utf-8").split("\n");
  fs.writeFileSync(envPath, lines.filter((line) => !missing.some((key) => line.startsWith(`${key}=`))).join("\n"));
}

describe("replaceKnownPasswords", () => {
  it("changes nothing in a new installation, where every password is random", () => {
    installed();
    const before = fs.readFileSync(envPath, "utf-8");
    expect(replaceKnownPasswords(envPath, TEMPLATE, cipher)).toEqual([]);
    expect(fs.readFileSync(envPath, "utf-8")).toBe(before);
    const env = read();
    expect(env.POSTGRES_APP_PASSWORD).toMatch(RANDOM);
    expect(env.POSTGRES_APP_PASSWORD).not.toBe(env.POSTGRES_PASSWORD);
    expect(env.POSTGRES_URL).toContain(`studio_app:${env.POSTGRES_APP_PASSWORD}@`);
    expect(env.MIGRATION_POSTGRES_URL).toContain(`postgres:${env.POSTGRES_PASSWORD}@`);
  });

  it("adds what an older version's file does not have, and keeps the rest", () => {
    installed("POSTGRES_APP_PASSWORD", "RENDER_WORKER_API_KEY");
    protectSecrets(envPath, TEMPLATE, cipher);
    const before = readBackendEnv(envPath, cipher);
    expect(replaceKnownPasswords(envPath, TEMPLATE, cipher).sort()).toEqual([
      "POSTGRES_APP_PASSWORD",
      "RENDER_WORKER_API_KEY",
    ]);
    protectSecrets(envPath, TEMPLATE, cipher);
    expect(read().POSTGRES_APP_PASSWORD).toMatch(RANDOM);
    expect(composeSecrets(envPath, cipher).RENDER_WORKER_API_KEY).toMatch(RANDOM);
    expect(readBackendEnv(envPath, cipher)).toMatchObject(before);
    expect(replaceKnownPasswords(envPath, TEMPLATE, cipher)).toEqual([]);
  });

  it("replaces public defaults, with one value for one password", () => {
    installed();
    upsertEnvValues(envPath, {
      POSTGRES_PASSWORD: "CHANGE_ME_local_dev_postgres_password_32chars",
      MIGRATION_POSTGRES_URL: "postgresql://postgres:CHANGE_ME_local_dev_postgres_password_32chars@postgres:5432/ulr",
      REDIS_URL: "rediss://:CHANGE_ME_local_dev_redis_password_32chars@redis:6380/0?a=b",
      OBJECT_STORAGE_SECRET_KEY: "minioadmin123",
      ORCHESTRATOR_API_KEYS: "CHANGE_ME_operator_key=mutate,read",
      MISSION_CONTROL_ADMIN_KEY: "CHANGE_ME_generate_with_openssl_rand_hex_32",
    });
    const redis = read().REDIS_PASSWORD;
    replaceKnownPasswords(envPath, TEMPLATE, cipher);
    const env = read();
    expect(env.POSTGRES_PASSWORD).toMatch(RANDOM);
    expect(env.MIGRATION_POSTGRES_URL).toBe(`postgresql://postgres:${env.POSTGRES_PASSWORD}@postgres:5432/ulr`);
    expect(env.REDIS_URL).toBe(`rediss://:${redis}@redis:6380/0?a=b`);
    expect(env.OBJECT_STORAGE_SECRET_KEY).toMatch(RANDOM);
    expect(env.ORCHESTRATOR_API_KEYS).toMatch(/^[0-9a-f]{64}=mutate,read$/);
    // Saved AI keys are encrypted with this one: it is not for this function to change.
    expect(env.MISSION_CONTROL_ADMIN_KEY).toContain("CHANGE_ME");
  });

  it("does not take a key for missing while Windows cannot open the saved ones", () => {
    installed("POSTGRES_APP_PASSWORD");
    protectSecrets(envPath, TEMPLATE, cipher);
    const closed = { ...cipher, isAvailable: () => false };
    expect(replaceKnownPasswords(envPath, TEMPLATE, closed)).toEqual(["POSTGRES_APP_PASSWORD"]);
    expect(read().INTERNAL_SERVICE_API_KEY).toBe("");
  });

  it("knows the same passwords as the services", () => {
    const python = fs.readFileSync(path.join(ROOT, "shared_runtime", "known_secrets.py"), "utf-8");
    const list = python.split("KNOWN_PASSWORDS: ")[1].split("{")[1].split("}")[0];
    expect([...list.matchAll(/"([^"]+)"/g)].map((found) => found[1]).sort()).toEqual([...KNOWN_PASSWORDS].sort());
    for (const value of ["CHANGE_ME_x", "change-in-production", "ci_dev_x", "Postgres"]) expect(isKnownPassword(value), value).toBe(true);
    expect(isKnownPassword("a".repeat(64))).toBe(false);
  });
});

describe("upsertEnvValues", () => {
  it("leaves the old file whole when it is stopped while writing", () => {
    installed();
    const before = fs.readFileSync(envPath, "utf-8");
    const write = fs.writeFileSync;
    vi.spyOn(fs, "writeFileSync").mockImplementation((file, data, options) => {
      write(file, String(data).slice(0, 10), options);
      throw new Error("the PC was switched off");
    });
    expect(() => upsertEnvValues(envPath, { POSTGRES_PASSWORD: "x" })).toThrow("switched off");
    expect(fs.readFileSync(envPath, "utf-8")).toBe(before);
  });
});

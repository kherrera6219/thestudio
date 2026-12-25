import fs from "fs";
import os from "os";
import path from "path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { generateEnvFile } from "./env-generator";
import { parseEnvText } from "./factory-stack";
import { composeSecrets, isProtectedKey, protectSecrets, readBackendEnv, secretsPath, type SecretCipher } from "./secrets";

const TEMPLATE = path.join(__dirname, "..", "..", "..", ".env.example");

/** Stands in for Windows: only the same account can decrypt. */
function account(name: string): SecretCipher {
  return {
    isAvailable: () => true,
    encrypt: (text) => Buffer.from(`${name}:${Buffer.from(text).toString("base64")}`),
    decrypt: (data) => {
      const [owner, body] = data.toString().split(":");
      if (owner !== name) throw new Error("not this account");
      return Buffer.from(body, "base64").toString();
    },
  };
}

let dir = "";
let envPath = "";
beforeEach(() => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), "studio-secrets-"));
  envPath = path.join(dir, "backend.env");
  generateEnvFile({ templatePath: TEMPLATE, outputEnvPath: envPath, llmKeys: { gemini: "AIza-real-key" } });
});
afterEach(() => fs.rmSync(dir, { recursive: true, force: true }));

describe("protectSecrets", () => {
  it("leaves no key as plain text and gives the studio the same values", () => {
    const before = readBackendEnv(envPath, account("kevin"));
    expect(protectSecrets(envPath, TEMPLATE, account("kevin"))).toBe("protected");

    const text = fs.readFileSync(envPath, "utf-8") + fs.readFileSync(secretsPath(envPath), "utf-8");
    for (const [key, value] of Object.entries(before)) {
      if (value && isProtectedKey(key)) expect(text, key).not.toContain(value);
    }
    expect(readBackendEnv(envPath, account("kevin"))).toEqual(before);
    const compose = composeSecrets(envPath, account("kevin"));
    expect(compose.GEMINI_API_KEY).toBe("AIza-real-key");
    expect(compose.MISSION_CONTROL_ADMIN_KEY).toMatch(/^[0-9a-f]{64}$/);
  });

  it("keeps the database passwords where the data can still be opened with them", () => {
    protectSecrets(envPath, TEMPLATE, account("kevin"));
    const env = parseEnvText(fs.readFileSync(envPath, "utf-8"));
    for (const key of ["POSTGRES_PASSWORD", "REDIS_PASSWORD", "OBJECT_STORAGE_SECRET_KEY"]) {
      expect(env[key], key).toMatch(/^[0-9a-f]{64}$/);
    }
  });

  it("moves a key typed into backend.env later", () => {
    protectSecrets(envPath, TEMPLATE, account("kevin"));
    fs.appendFileSync(envPath, "XAI_API_KEY=xai-typed\n");
    protectSecrets(envPath, TEMPLATE, account("kevin"));
    expect(fs.readFileSync(envPath, "utf-8")).not.toContain("xai-typed");
    expect(composeSecrets(envPath, account("kevin"))).toMatchObject({
      XAI_API_KEY: "xai-typed",
      GEMINI_API_KEY: "AIza-real-key",
    });
  });

  it("still starts when Windows can't decrypt the file", () => {
    protectSecrets(envPath, TEMPLATE, account("kevin"));
    const database = parseEnvText(fs.readFileSync(envPath, "utf-8")).POSTGRES_PASSWORD;
    expect(protectSecrets(envPath, TEMPLATE, account("someone else"))).toBe("replaced");
    const env = readBackendEnv(envPath, account("someone else"));
    expect(env.INTERNAL_SERVICE_API_KEY).toMatch(/^[0-9a-f]{64}$/);
    expect(env.GEMINI_API_KEY).toBe("");
    expect(env.POSTGRES_PASSWORD).toBe(database);
    expect(fs.readdirSync(dir).some((name) => name.includes(".locked-"))).toBe(true);
    expect(protectSecrets(envPath, TEMPLATE, account("someone else"))).toBe("protected");
  });

  it("changes nothing where the system has no encrypted storage", () => {
    const before = fs.readFileSync(envPath, "utf-8");
    const none = { ...account("x"), isAvailable: () => false };
    expect(protectSecrets(envPath, TEMPLATE, none)).toBe("unavailable");
    expect(fs.readFileSync(envPath, "utf-8")).toBe(before);
    expect(readBackendEnv(envPath, none).GEMINI_API_KEY).toBe("AIza-real-key");
  });
});

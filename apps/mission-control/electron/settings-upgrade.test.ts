import fs from "fs";
import os from "os";
import path from "path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { RETIRED_NAMES, settingProblems } from "../app/lib/settings-check";
import { generateEnvFile } from "./env-generator";
import { parseEnvText } from "./factory-stack";
import { protectSecrets, readBackendEnv, type SecretCipher } from "./secrets";
import { replaceKnownPasswords } from "./service-passwords";
import { upgradeSettings } from "./settings-upgrade";

const ROOT = path.join(__dirname, "..", "..", "..");
const TEMPLATE = path.join(ROOT, ".env.example");
const INSTALLED = path.join(ROOT, "tests", "fixtures", "installed");
const VERSION = "2.5.0";
const cipher: SecretCipher = {
  isAvailable: () => true,
  encrypt: (text) => Buffer.from(Buffer.from(text).toString("base64")),
  decrypt: (data) => Buffer.from(data.toString(), "base64").toString(),
};

let dir = "";
let envPath = "";
beforeEach(() => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), "studio-upgrade-"));
  envPath = path.join(dir, "backend.env");
});
afterEach(() => {
  vi.restoreAllMocks();
  fs.rmSync(dir, { recursive: true, force: true });
});

const file = (name: string) => fs.readFileSync(path.join(dir, name), "utf-8");
const upgrade = (over: Partial<Parameters<typeof upgradeSettings>[0]> = {}) =>
  upgradeSettings({ envPath, templatePath: TEMPLATE, cipher, version: VERSION, ...over });

/** The data folder of a studio of that version. */
function install(version: string): Record<string, string> {
  fs.copyFileSync(path.join(INSTALLED, `backend-${version}.env`), envPath);
  const secrets = path.join(INSTALLED, `backend-${version}.secrets.json`);
  if (fs.existsSync(secrets)) {
    const values: unknown = JSON.parse(fs.readFileSync(secrets, "utf-8"));
    fs.writeFileSync(path.join(dir, "backend.secrets"), cipher.encrypt(JSON.stringify(values)));
  }
  return readBackendEnv(envPath, cipher);
}

describe.each(["2.3.0", "2.4.0"])("the settings of an installed %s", (version) => {
  it("get what is new and lose what is retired; every other value stays", () => {
    const before = install(version);
    // As the app does it at its start (main.ts).
    protectSecrets(envPath, TEMPLATE, cipher);
    const { added, removed, environment } = upgrade();
    expect(environment).toBe(true);
    expect(added).toContain("STUDIO_JOB_LEASE_SECONDS");
    expect(removed).toContain("APPROVAL_TTL_SECONDS");
    // A password is never written as the placeholder of the public example.
    expect(added).not.toContain("POSTGRES_APP_PASSWORD");
    expect(replaceKnownPasswords(envPath, TEMPLATE, cipher)).toEqual(["POSTGRES_APP_PASSWORD"]);
    protectSecrets(envPath, TEMPLATE, cipher);

    const after = readBackendEnv(envPath, cipher);
    const kept = Object.entries(before).filter(([name]) => !RETIRED_NAMES.includes(name) && name !== "ENVIRONMENT");
    expect(kept.length).toBeGreaterThan(200);
    expect(after).toMatchObject(Object.fromEntries(kept));
    expect(kept.filter(([, value]) => value.includes("invented-")).length).toBeGreaterThan(12);
    expect(after.API_RATE_LIMIT_PER_MINUTE).toBe("500");
    expect(after.ENVIRONMENT).toBe("desktop");
    expect(after.POSTGRES_APP_PASSWORD).toMatch(/^[0-9a-f]{64}$/);
    // Nothing is missing, unknown or unusable any more.
    expect(Object.keys(parseEnvText(fs.readFileSync(TEMPLATE, "utf-8"))).filter((name) => !(name in after))).toEqual([]);
    expect(settingProblems(after)).toEqual([]);
  });

  it("are changed once, and kept as they were", () => {
    install(version);
    protectSecrets(envPath, TEMPLATE, cipher);
    const before = file("backend.env");
    upgrade();
    expect(file(`backend.env.before-${VERSION}`)).toBe(before);
    // The copy must not bring the readable keys back.
    expect(before).not.toContain("invented-mission-control-admin-key");
    const after = file("backend.env");
    const files = fs.readdirSync(dir).sort();
    expect(upgrade()).toEqual({ added: [], removed: [], environment: false });
    expect(file("backend.env")).toBe(after);
    expect(fs.readdirSync(dir).sort()).toEqual(files);
  });
});

describe("upgradeSettings", () => {
  it("only gives a new installation its environment", () => {
    generateEnvFile({ templatePath: TEMPLATE, outputEnvPath: envPath, llmKeys: {} });
    expect(upgrade()).toEqual({ added: [], removed: [], environment: true });
  });

  it("leaves every other line alone, also its line ends and spaces", () => {
    fs.writeFileSync(envPath, "# mine\r\nREDIS_PASSWORD = a b \r\nSTUDIO_MODE=x\r\nMY_OWN=1\r\nENVIRONMENT=dev\r\n\r\n");
    upgrade();
    expect(file("backend.env")).toMatch(
      /^# mine\r\nREDIS_PASSWORD = a b \r\nMY_OWN=1\r\nENVIRONMENT=desktop\r\n\r\n# New in version 2\.5\.0\.[^\r]*\r\n/,
    );
    expect(file("backend.env").replaceAll("\r\n", "")).not.toContain("\n");
  });

  it("takes a retired key out of backend.secrets too, and keeps that file", () => {
    install("2.4.0");
    const secrets = path.join(dir, "backend.secrets");
    const values = { ...JSON.parse(cipher.decrypt(fs.readFileSync(secrets))), DEMO_API_KEY: "invented-demo" };
    fs.writeFileSync(secrets, cipher.encrypt(JSON.stringify(values)));
    expect(upgrade().removed).toContain("DEMO_API_KEY");
    const after = JSON.parse(cipher.decrypt(fs.readFileSync(secrets))) as Record<string, string>;
    expect({ ...after, DEMO_API_KEY: "invented-demo" }).toEqual(values);
    expect(after).not.toHaveProperty("DEMO_API_KEY");
    expect(JSON.parse(cipher.decrypt(fs.readFileSync(`${secrets}.before-${VERSION}`)))).toEqual(values);
  });

  it.each([
    ["", "desktop"], ["Development", "desktop"], ["development# mine", "desktop"], ["desktop", "desktop"],
    ["production", "production"], ["stage", "stage"],
  ])("ENVIRONMENT=%s becomes %s", (was, is) => {
    fs.writeFileSync(envPath, `ENVIRONMENT=${was}\n`);
    upgrade();
    expect(parseEnvText(file("backend.env")).ENVIRONMENT).toBe(is);
  });

  it.each(["backend.env.partial", `backend.env.before-${VERSION}.partial`])(
    "leaves the old file whole when the PC is switched off while it writes %s",
    (stopsAt) => {
      install("2.3.0");
      const before = file("backend.env");
      const write = fs.writeFileSync;
      vi.spyOn(fs, "writeFileSync").mockImplementation((target, data, options) => {
        const stops = path.basename(String(target)) === stopsAt;
        write(target, stops ? String(data).slice(0, 10) : data, options);
        if (stops) throw new Error("switched off");
      });
      expect(() => upgrade()).toThrow("switched off");
      vi.restoreAllMocks();
      expect(file("backend.env")).toBe(before);
      expect(upgrade().added.length).toBeGreaterThan(0);
      expect(file(`backend.env.before-${VERSION}`)).toBe(before);
    },
  );
});

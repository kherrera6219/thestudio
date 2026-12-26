// @vitest-environment node
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { GET } from "../../api/settings/route";
import { register } from "../../../instrumentation";
import { checkAtStart } from "./config";
import { hasOperatorSession } from "./operator-session";

const GOOD = "b2".repeat(32);
const request = new Request("http://localhost:3200/api/settings");

let warn = vi.spyOn(console, "warn");
beforeEach(() => {
  warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
  for (const name of ["OPERATOR_SESSION_BYPASS", "MISSION_CONTROL_BYPASS_AUTH", "VAULT_ADMIN_KEY", "STUDIO_STRICT_SETTINGS"]) vi.stubEnv(name, "");
  vi.stubEnv("MISSION_CONTROL_ADMIN_KEY", GOOD);
  vi.stubEnv("ENVIRONMENT", "production");
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("the start of the console", () => {
  it("is fine with good settings", () => {
    expect(checkAtStart()).toEqual([]);
    expect(warn).not.toHaveBeenCalled();
  });

  it.each([
    ["OPERATOR_SESSION_BYPASS", "true"],
    ["MISSION_CONTROL_BYPASS_AUTH", "1"],
    ["MISSION_CONTROL_ADMIN_KEY", ""],
    ["MISSION_CONTROL_SESSION_SECRET", "CHANGE_ME_generate"],
  ])("refuses %s=%s on a server only", (name, value) => {
    vi.stubEnv(name, value);
    for (const environment of ["staging", "production", "live"]) {
      vi.stubEnv("ENVIRONMENT", environment);
      expect(checkAtStart().join()).toContain(name);
    }
    for (const environment of ["", "development", "desktop"]) {
      vi.stubEnv("ENVIRONMENT", environment);
      expect(checkAtStart()).toEqual([]);
    }
  });

  it("warns about a value it can't use, and stops when it is strict, but never on the desktop", () => {
    vi.stubEnv("ENVIRONMENT", "development");
    vi.stubEnv("MISSION_CONTROL_SESSION_TTL_SECONDS", "a day");
    expect(checkAtStart()).toEqual([]);
    expect(warn).toHaveBeenCalledWith(
      'setting MISSION_CONTROL_SESSION_TTL_SECONDS is "a day": it must be a whole number. The default is used (28800).',
    );
    vi.stubEnv("STUDIO_STRICT_SETTINGS", "on");
    expect(checkAtStart()).toHaveLength(1);
    vi.stubEnv("ENVIRONMENT", "desktop");
    expect(checkAtStart()).toEqual([]);
  });

  it("ends the server when there is a reason, and names it", async () => {
    const exit = vi.spyOn(process, "exit").mockImplementation((() => undefined) as never);
    const error = vi.spyOn(console, "error").mockImplementation(() => undefined);
    vi.stubEnv("NEXT_RUNTIME", "nodejs");
    await register();
    expect(exit).not.toHaveBeenCalled();
    vi.stubEnv("OPERATOR_SESSION_BYPASS", "true");
    await register();
    expect(exit).toHaveBeenCalledWith(1);
    expect(error.mock.calls[0][0]).toContain("OPERATOR_SESSION_BYPASS is on, so nobody has to sign in");
  });
});

it("never leaves a server unlocked, even if it did start", () => {
  vi.stubEnv("OPERATOR_SESSION_BYPASS", "true");
  expect(hasOperatorSession(request)).toBe(false);
  vi.stubEnv("ENVIRONMENT", "desktop");
  expect(hasOperatorSession(request)).toBe(true);
});

it("shows its own problems to the person who runs it", async () => {
  vi.stubEnv("VAULT_ENFORCE_SLOT_TTL", "sure");
  expect((await GET(request)).status).toBe(401);
  vi.stubEnv("ENVIRONMENT", "development");
  vi.stubEnv("OPERATOR_SESSION_BYPASS", "true");
  const { problems } = (await (await GET(request)).json()) as { problems: { name: string }[] };
  expect(problems.map(({ name }) => name)).toEqual(["VAULT_ENFORCE_SLOT_TTL"]);
});

it("is the only file of the console's server that reads the environment", () => {
  const root = path.join(__dirname, "..", "..", "..");
  // Next.js puts these into the pages while it builds them, or sets them itself.
  const others = /process\.env\.(NODE_ENV|VITEST|NEXT_RUNTIME|NEXT_PUBLIC_[A-Z_]+)\b/g;
  const files = readdirSync(path.join(root, "app"), { recursive: true, encoding: "utf-8" })
    .filter((name) => /\.tsx?$/.test(name) && !/\.test\.|[\\/]test[\\/]/.test(name))
    .map((name) => path.join("app", name));
  const readers = [...files, "proxy.ts", "instrumentation.ts"].filter((name) =>
    readFileSync(path.join(root, name), "utf-8").replace(others, "").includes("process.env"),
  );
  expect(readers).toEqual([path.join("app", "lib", "server", "config.ts")]);
});

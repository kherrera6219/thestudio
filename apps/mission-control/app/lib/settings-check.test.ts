// @vitest-environment node
import { readFileSync } from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

import { checkValue, environmentOf, readFlag, readNumber, readText, sentence, settingProblems, unknownName } from "./settings-check";

// Read, not imported: the console's image is built without the folder it is in.
const cases = JSON.parse(
  readFileSync(path.join(__dirname, "../../../../tests/fixtures/settings_cases.json"), "utf-8"),
) as { values: [string, string, string | null][]; names: [string, string | null][] };
const told = (problem: ReturnType<typeof checkValue>) => problem && sentence(problem);

describe("the checks of the settings", () => {
  it.each(cases.values)("say the same as the services: %s=%s", (name, value, expected) => {
    expect(told(checkValue(name, value))).toBe(expected);
  });
  it.each(cases.names)("know the same names as the services: %s", (name, expected) => {
    expect(told(unknownName(name))).toBe(expected);
  });

  it("list every problem, or only the console's", () => {
    const env = { STUDIO_MAX_REQUEST_BYTES: "-1", STUDIO_COMPARE_TAKES: "x", STUDIO_TYPO: "1", OTHER: "1" };
    expect(settingProblems(env).map(({ name }) => name)).toEqual(["STUDIO_COMPARE_TAKES", "STUDIO_MAX_REQUEST_BYTES", "STUDIO_TYPO"]);
    expect(settingProblems(env, "console").map(({ name }) => name)).toEqual(["STUDIO_MAX_REQUEST_BYTES", "STUDIO_TYPO"]);
  });
});

describe("reading a setting", () => {
  it("gives the default for what is empty or can't be used", () => {
    expect(readText({ VAULT_KV_MOUNT: " " }, "VAULT_KV_MOUNT")).toBe("secret");
    expect(readText({ VAULT_KV_MOUNT: " kv " }, "VAULT_KV_MOUNT")).toBe("kv");
    expect(readNumber({ VAULT_SLOT_TTL_DAYS: "0.5" }, "VAULT_SLOT_TTL_DAYS")).toBe(1);
    expect(readNumber({ MISSION_CONTROL_SESSION_TTL_SECONDS: "-1" }, "MISSION_CONTROL_SESSION_TTL_SECONDS")).toBe(28800);
    expect(readNumber({ STUDIO_MAX_REQUEST_BYTES: "2 MB" }, "STUDIO_MAX_REQUEST_BYTES")).toBe(2097152);
    expect(readFlag({ OPERATOR_SESSION_BYPASS: "On" }, "OPERATOR_SESSION_BYPASS")).toBe(true);
    expect(readFlag({ OPERATOR_SESSION_BYPASS: "treu" }, "OPERATOR_SESSION_BYPASS")).toBe(false);
    expect(readFlag({}, "MISSION_CONTROL_SESSION_SECURE")).toBeNull();
  });

  it("takes an environment nobody knows for the strictest", () => {
    expect([undefined, "dev", "Desktop", "stage", "prod", "live"].map(environmentOf)).toEqual([
      "development", "development", "desktop", "staging", "production", "production",
    ]);
  });
});

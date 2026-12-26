// @vitest-environment node
import fs from "fs";
import os from "os";
import path from "path";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const electron = vi.hoisted(() => ({
  folder: "",
  app: { getPath: () => electron.folder, getVersion: () => "2.4.0", relaunch: vi.fn(), exit: vi.fn() },
  dialog: { showMessageBoxSync: vi.fn<(options: unknown) => number>(() => 1) },
}));
vi.mock("electron", () => electron);

import { installCrashHandlers, lastCrashReport, recordProcessIncident } from "./diagnostics";

const SECRET = "sk-ant-do-not-write-this";
const files = () => path.join(electron.folder, "Diagnostics");
const read = (name: string) => fs.readFileSync(path.join(files(), name), "utf-8");

beforeEach(() => {
  electron.folder = fs.mkdtempSync(path.join(os.tmpdir(), "diagnostics-"));
  vi.stubEnv("ANTHROPIC_API_KEY", SECRET);
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
  fs.rmSync(electron.folder, { recursive: true, force: true });
});

describe("the diagnostics folder", () => {
  it("holds the last crash report, with the names of secrets and never their values", () => {
    expect(lastCrashReport()).toBeNull();
    recordProcessIncident("render-process-gone", { reason: "oom" });
    recordProcessIncident("did-fail-load", { errorCode: -2 });
    const report = JSON.parse(lastCrashReport()!) as Record<string, unknown>;
    expect(report).toMatchObject({ crash_kind: "did-fail-load", errorCode: -2, app_version: "2.4.0", uploads_disabled: true });
    expect(report.redacted_secret_env_names).toContain("ANTHROPIC_API_KEY");
    expect(lastCrashReport()).not.toContain(SECRET);
  });

  it("does not make a crash worse when the disk refuses the report", () => {
    electron.folder = path.join(electron.folder, "file");
    fs.writeFileSync(electron.folder, "");
    expect(recordProcessIncident("oom", {})).toBe("");
    electron.folder = path.dirname(electron.folder);
  });
});

describe("a crash of the app itself", () => {
  const log = vi.fn();
  /** What the app does on `event`; the test runner's own process is left alone. */
  function crash(event: string, error: unknown) {
    const handlers = new Map<string, (error: unknown) => void>();
    vi.spyOn(process, "on").mockImplementation(((name: string, handler: (error: unknown) => void) => {
      handlers.set(name, handler);
      return process;
    }) as typeof process.on);
    installCrashHandlers({ mask: (text) => text.replaceAll(SECRET, "[hidden]"), log });
    handlers.get(event)!(error);
  }

  it("writes a report, says where, and restarts when asked", () => {
    electron.dialog.showMessageBoxSync.mockReturnValueOnce(0);
    crash("uncaughtException", new TypeError("boom"));
    expect(JSON.parse(read("crash-report.json"))).toMatchObject({
      crash_kind: "uncaughtException", error_name: "TypeError", error_message: "boom",
    });
    expect(electron.dialog.showMessageBoxSync.mock.calls[0][0]).toMatchObject({
      detail: expect.stringContaining(path.join(files(), "crash-report.json")) as string,
    });
    expect(electron.app.relaunch).toHaveBeenCalled();
    expect(electron.app.exit).toHaveBeenCalledWith(1);
  });

  it("masks the report, also inside lists, and cuts a text without end", () => {
    const error = new Error(`refused ${SECRET} ${"x".repeat(10_000)}`);
    crash("uncaughtException", error);
    expect(read("crash-report.json")).not.toContain(SECRET);
    expect(read("crash-report.json")).toContain("refused [hidden]");
    expect(read("crash-report.json").length).toBeLessThan(12_000);
    expect(log).toHaveBeenCalledWith(expect.stringMatching(/^uncaughtException: refused/));
  });

  it("quits when the person says so, or when no window can be shown", () => {
    crash("unhandledRejection", "just text");
    expect(JSON.parse(read("crash-report.json"))).toMatchObject({ error_message: "just text" });
    electron.dialog.showMessageBoxSync.mockImplementationOnce(() => { throw new Error("no display"); });
    crash("uncaughtException", new Error("boom"));
    expect(electron.app.relaunch).not.toHaveBeenCalled();
    expect(electron.app.exit).toHaveBeenCalledTimes(2);
  });
});

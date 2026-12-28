// @vitest-environment node
import fs from "fs";
import path from "path";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { IPC_CHANNELS, type PcHealth } from "../app/lib/electron-bridge";
import type { HealthItem, ServiceStates } from "./health-source";
import { DEV, installed, open, running, SLOW_START } from "./test/open-app";
import { launch, SAME_BUILD, shutDown, VERSION, type Options } from "./test/shell";
import { unzipTexts } from "./test/unzip";
import { TLS_BUNDLES, CERT_DAYS, createTlsBundle, writeBundle } from "./tls-certs";
import { daysLeft } from "./tls-renewal";

vi.setConfig({ testTimeout: 30_000 });

beforeEach(() => {
  // Only the timers that wait: the rest of Node keeps its own.
  vi.useFakeTimers({ toFake: ["setTimeout", "setInterval", "clearTimeout", "clearInterval"], shouldAdvanceTime: true });
});
afterEach(shutDown);

it("looks at Docker and the PC's drive for the Health page, also while the studio is down", async () => {
  const shell = await open({
    docker: ([command]) =>
      command === "ps" ? { output: "postgres\texited\tExited (1) 5 seconds ago\nredis\trunning\tUp 2 hours (healthy)\n" } : undefined,
  });
  fs.mkdirSync(shell.app.getPath("userData"), { recursive: true });
  const found = (await shell.invoke(IPC_CHANNELS.HEALTH_PC)) as PcHealth;
  const states = Object.fromEntries(found.services.map(({ service, state }) => [service, state]));
  expect(found.docker).toBe("running");
  expect(states).toMatchObject({ postgres: "stopped", redis: "running", orchestrator: "missing" });
  expect(found.drive!.freeBytes).toBeGreaterThan(0);
});

describe("which pages may use the desktop app", () => {
  it("answers the console and refuses every other page", async () => {
    const shell = await open();
    expect(await shell.invoke(IPC_CHANNELS.APP_PLATFORM)).toBe("win32");
    expect(await shell.invoke(IPC_CHANNELS.UPDATER_GET_VERSION)).toBe(VERSION);
    for (const channel of [IPC_CHANNELS.APP_PLATFORM, IPC_CHANNELS.HEALTH_PC, IPC_CHANNELS.DIAGNOSTICS_GENERATE]) {
      await expect(shell.invoke(channel, undefined, "http://localhost.evil.example/")).rejects.toThrow(
        "this page may not use the desktop app",
      );
    }
    shell.send(IPC_CHANNELS.WINDOW_MINIMIZE, "https://evil.example/");
    expect(shell.consoleWindow()!.minimized).toBe(false);
    shell.send(IPC_CHANNELS.WINDOW_MINIMIZE);
    expect(shell.consoleWindow()!.minimized).toBe(true);
  });

  it("keeps other sites out of the window and opens web links in the browser", async () => {
    const shell = await open();
    let openWindow: (details: { url: string }) => { action: string } = () => ({ action: "none" });
    const listeners = new Map<string, (event: unknown, url: string) => void>();
    shell.app.emit("web-contents-created", {}, {
      setWindowOpenHandler: (handler: typeof openWindow) => { openWindow = handler; },
      on: (name: string, listener: (event: unknown, url: string) => void) => listeners.set(name, listener),
    });
    expect(openWindow({ url: `${DEV}/screening` })).toEqual({ action: "allow" });
    expect(openWindow({ url: "https://docs.example/" })).toEqual({ action: "deny" });
    expect(shell.shell.openExternal).toHaveBeenCalledWith("https://docs.example/");
    expect(openWindow({ url: "file:///C:/Windows/calc.exe" })).toEqual({ action: "deny" });
    expect(shell.shell.openExternal).toHaveBeenCalledTimes(1);

    const preventDefault = vi.fn();
    listeners.get("will-navigate")!({ preventDefault }, `${DEV}/agents`);
    expect(preventDefault).not.toHaveBeenCalled();
    listeners.get("will-redirect")!({ preventDefault }, "https://evil.example/");
    expect(preventDefault).toHaveBeenCalled();
  });

  it("never gives a page the camera, and gives other pages nothing", async () => {
    const { permissions } = await open();
    const ask = (permission: string, url: string) => {
      const callback = vi.fn();
      permissions.request!({ getURL: () => url }, permission, callback);
      return callback.mock.calls[0][0] as boolean;
    };
    expect(ask("notifications", DEV)).toBe(true);
    expect(ask("media", DEV)).toBe(false);
    expect(ask("notifications", "https://evil.example/")).toBe(false);
    expect(permissions.check!(null, "fullscreen", DEV)).toBe(true);
    expect(permissions.check!(null, "geolocation", DEV)).toBe(false);
  });
});

describe("the console window", () => {
  it("runs pages without access to Node", async () => {
    const shell = await open();
    expect(shell.consoleWindow()!.options.webPreferences).toMatchObject({
      contextIsolation: true, nodeIntegration: false, sandbox: true,
    });
  });

  it("fills the screen and back, and tells the title bar", async () => {
    const shell = await open();
    const window = shell.consoleWindow()!;
    shell.send(IPC_CHANNELS.WINDOW_MAXIMIZE);
    expect(await shell.invoke(IPC_CHANNELS.WINDOW_IS_MAXIMIZED)).toBe(true);
    shell.send(IPC_CHANNELS.WINDOW_MAXIMIZE);
    expect(await shell.invoke(IPC_CHANNELS.WINDOW_IS_MAXIMIZED)).toBe(false);
    expect(window.sent).toEqual([
      [IPC_CHANNELS.WINDOW_STATE_CHANGED, true],
      [IPC_CHANNELS.WINDOW_STATE_CHANGED, false],
    ]);
  });

  it("goes to the tray when closed, says so once, and comes back", async () => {
    const shell = await open();
    const window = shell.consoleWindow()!;
    shell.send(IPC_CHANNELS.WINDOW_CLOSE);
    expect(window.visible).toBe(false);
    expect(window.gone).toBe(false);
    window.minimized = true;
    shell.tray().showWindow("/screening");
    expect(window).toMatchObject({ visible: true, minimized: false });
    expect(window.sent).toContainEqual(["navigate", "/screening"]);
    window.close();
    shell.app.emit("second-instance");
    expect(window.visible).toBe(true);
    expect(shell.notices).toHaveLength(1);
  });

  it("really closes once the person quits", async () => {
    const shell = await open();
    const window = shell.consoleWindow()!;
    shell.tray().quit();
    expect(shell.app.quit).toHaveBeenCalled();
    expect(shell.trayState.destroyed).toBe(true);
    window.close();
    expect(window.gone).toBe(true);
    expect(shell.dockerCalls).toEqual([]);
  });

  it("tries a page that did not load once more, then asks", async () => {
    const answers = [0, 1, 2];
    const shell = await open({ answer: () => answers.shift() ?? 0 });
    const window = shell.consoleWindow()!;
    const fail = (code = -102) =>
      window.webContents.emit("did-fail-load", {}, code, "ERR_CONNECTION_REFUSED", DEV, true);
    fail(-3); // a cancelled load is not a failure
    fail();
    await vi.advanceTimersByTimeAsync(1500);
    expect(window.loads).toHaveLength(2);
    expect(shell.dialogs).toHaveLength(0);

    fail();
    await vi.waitFor(() => expect(window.loads).toHaveLength(3));
    expect(shell.dialogs[0].title).toBe("theStudio Console failed to load");
    fail();
    await vi.advanceTimersByTimeAsync(1500);
    fail();
    await vi.waitFor(() => expect(shell.shell.openPath).toHaveBeenCalledWith(path.join(shell.data, "Logs")));
    fail();
    await vi.waitFor(() => expect(shell.app.quit).toHaveBeenCalled());
  });

  it("offers to reload after a crash and keeps a report", async () => {
    const answers = [0, 1, 2];
    const shell = await open({ answer: () => answers.shift() ?? 0 });
    const window = shell.consoleWindow()!;
    const crash = (reason: string) => window.webContents.emit("render-process-gone", {}, { reason, exitCode: 5 });
    crash("clean-exit");
    expect(shell.dialogs).toHaveLength(0);
    crash("oom");
    await vi.waitFor(() => expect(window.loads).toHaveLength(2));
    expect(shell.dialogs[0].detail).toContain("oom");
    expect(shell.crash()).toMatchObject({ crash_kind: "render-process-gone", reason: "oom" });
    crash("crashed");
    await vi.waitFor(() => expect(shell.shell.openPath).toHaveBeenCalled());
    crash("crashed");
    await vi.waitFor(() => expect(shell.app.quit).toHaveBeenCalled());
  });

  it("keeps a report when a helper process ends", async () => {
    const shell = await open();
    shell.app.emit("child-process-gone", {}, { type: "GPU", reason: "crashed", exitCode: 9 });
    expect(shell.crash()).toMatchObject({ crash_kind: "child-process-gone", type: "GPU" });
  });
});

describe("files and folders", () => {
  it("opens the studio's folders and no others", async () => {
    const shell = await open();
    const inside = path.join(shell.paths.documents, "film");
    fs.mkdirSync(inside);
    fs.writeFileSync(path.join(inside, "boat.mp4"), "");
    const folder = (value: unknown) => shell.invoke(IPC_CHANNELS.SHELL_OPEN_ARTIFACT_DIR, value);
    await folder(inside);
    expect(shell.shell.openPath).toHaveBeenLastCalledWith(inside);
    await folder(path.join(inside, "boat.mp4"));
    expect(shell.shell.openPath).toHaveBeenCalledTimes(2);
    expect(shell.shell.openPath).toHaveBeenLastCalledWith(inside);

    const outside = path.dirname(shell.paths.documents);
    for (const refused of [undefined, 7, " ", "film", "\\\\server\\share", outside, `${inside}/../..`, path.join(inside, "gone")]) {
      await folder(refused);
    }
    expect(shell.shell.openPath).toHaveBeenCalledTimes(2);
  });

  it("asks where to save a video, and reports a cancelled or failed save", async () => {
    const shell = await open();
    const request = { productionId: "prod-1", assetId: "m1", name: "Paper Boat" };
    expect(await shell.invoke(IPC_CHANNELS.VIDEO_SAVE, request)).toEqual({ cancelled: true });
    const file = path.join(shell.paths.videos, "boat.mp4");
    shell.dialog.showSaveDialog.mockResolvedValueOnce({ canceled: false, filePath: file });
    expect(await shell.invoke(IPC_CHANNELS.VIDEO_SAVE, request)).toEqual({ path: file });
    expect(fs.readFileSync(file, "utf-8")).toBe("frames");
    expect(shell.dialog.showSaveDialog.mock.calls[0][1]).toMatchObject({
      defaultPath: path.join(shell.paths.videos, "Paper Boat.mp4"),
    });
    expect(await shell.invoke(IPC_CHANNELS.VIDEO_SAVE, { ...request, assetId: "../x" })).toHaveProperty("error");
    expect(shell.log()).toContain("save video failed");
  });

  it("asks where to save an export, and shows the studio's reason when there is none", async () => {
    const shell = await open();
    const request = { productionId: "prod-1", name: "Paper Boat" };
    expect(await shell.invoke(IPC_CHANNELS.EXPORT_SAVE, request)).toEqual({ cancelled: true });
    expect(shell.dialog.showSaveDialog.mock.calls[0][1]).toMatchObject({
      defaultPath: path.join(shell.paths.documents, "Paper Boat.zip"),
    });
    // What answers here sends a video, which is no export.
    const file = path.join(shell.paths.documents, "boat.zip");
    shell.dialog.showSaveDialog.mockResolvedValueOnce({ canceled: false, filePath: file });
    expect(await shell.invoke(IPC_CHANNELS.EXPORT_SAVE, request)).toHaveProperty("error");
    expect(fs.existsSync(file)).toBe(false);
  });

  it("plays a copy of a video in the PC's own player", async () => {
    const shell = await open();
    const request = { productionId: "prod-1", assetId: "m1", name: "Paper Boat" };
    const { path: copy } = (await shell.invoke(IPC_CHANNELS.VIDEO_OPEN, request)) as { path: string };
    expect(shell.shell.openPath).toHaveBeenCalledWith(copy);
    shell.shell.openPath.mockResolvedValueOnce("no app for .mp4");
    expect(await shell.invoke(IPC_CHANNELS.VIDEO_OPEN, request)).toEqual({
      error: "Windows could not open the video: no app for .mp4",
    });
  });

  it("makes the second copy where the person chose, and lets a page name no folder", async () => {
    const shell = await installed();
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toMatch(/^http:/), SLOW_START);
    const ask = (action: unknown) => shell.invoke(IPC_CHANNELS.BACKUP_SECOND_COPY, action);
    expect(await ask("status")).toMatchObject({ state: "none", folder: null });
    for (const action of ["constructor", "", { choose: "C:\\" }]) await expect(ask(action)).rejects.toThrow("unknown request");
    shell.dialog.showOpenDialog.mockResolvedValueOnce({ canceled: true, filePaths: [] });
    expect(await ask("choose")).toMatchObject({ state: "none" });

    const drive = path.join(shell.paths.documents, "drive");
    fs.mkdirSync(drive);
    shell.dialog.showOpenDialog.mockResolvedValueOnce({ canceled: false, filePaths: [drive] });
    expect(await ask("choose")).toMatchObject({ folder: path.join(drive, "theStudio backups") });
    await vi.waitFor(async () => expect(await ask("status")).toMatchObject({ state: "ok", copies: 0 }));

    // The drive is away for a good week: the minute check says so, once.
    fs.rmSync(drive, { recursive: true });
    const later = Date.now() + 9 * 86_400_000;
    const clock = vi.spyOn(Date, "now").mockImplementation(() => later);
    await vi.advanceTimersByTimeAsync(180_000);
    await vi.waitFor(() => expect(shell.notices.map((notice) => notice.title)).toEqual(["Your backups have no recent second copy"]));
    clock.mockRestore();
    expect(await ask("forget")).toMatchObject({ state: "none", declined: true });
  });
});

describe("updates of the app", () => {
  it("answers the page, which cannot name what is installed", async () => {
    const shell = await launch();
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
    expect(await shell.invoke(IPC_CHANNELS.UPDATER_ACT, "status")).toMatchObject({ version: VERSION, release: false, check: true });
    await expect(shell.invoke(IPC_CHANNELS.UPDATER_ACT, "https://example.com/x.exe")).rejects.toThrow("unknown request");
  });
});

describe("the console's own server", () => {
  const start = async (options: Options = {}) => {
    const shell = await installed({ gateway: running, ...options });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
    return shell;
  };

  it("only trusts requests from this window, and stops with the app", async () => {
    const shell = await start();
    const [server] = shell.servers;
    const token = server.env.MISSION_CONTROL_DESKTOP_TOKEN;
    expect(token).toMatch(/^[0-9a-f]{64}$/);
    const callback = vi.fn();
    shell.permissions.header!({ requestHeaders: { Accept: "*/*" } }, callback);
    expect(callback).toHaveBeenCalledWith({ requestHeaders: { Accept: "*/*", "X-Desktop-Auth": token } });
    shell.tray().quit();
    expect(server.killed).toBe(true);
  });

  it("keeps its address between starts, so the page keeps what it stored", async () => {
    const shell = await start();
    const saved = JSON.parse(fs.readFileSync(path.join(shell.data, "embedded-port.json"), "utf-8")) as { port: number };
    expect(shell.consoleWindow()!.url).toBe(`http://localhost:${saved.port}`);
  });

  it("keeps a report when it stops on its own", async () => {
    const shell = await start();
    shell.servers[0].emit("exit", 1);
    expect(shell.crash()).toMatchObject({ crash_kind: "embedded-server-exit", exitCode: 1 });
  });

  it("says why the app cannot open when it does not start", async () => {
    const shell = await installed({ gateway: running });
    vi.stubGlobal("fetch", async (url: string) => {
      if (url.endsWith("/readyz")) return Response.json(SAME_BUILD);
      throw new Error("connection refused");
    });
    await vi.waitFor(() => expect(shell.servers).toHaveLength(1));
    shell.servers[0].emit("error", new Error("spawn ENOENT"));
    await vi.waitFor(() => expect(shell.app.quit).toHaveBeenCalled());
    expect(shell.dialog.showErrorBox).toHaveBeenCalledWith(
      "theStudio Console could not start",
      expect.stringContaining("spawn ENOENT"),
    );
  });
});

describe("the tray", () => {
  it("stops and starts the studio", async () => {
    let up = true;
    const shell = await installed({
      gateway: () => (up ? SAME_BUILD : null),
      docker: (args) => {
        if (args.at(-1) === "stop") up = false;
        if (args.includes("up")) up = true;
        return undefined;
      },
    });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
    shell.tray().stopFactory();
    await vi.waitFor(() => expect(shell.trayState).toMatchObject({ health: "stopped", busy: null }));
    shell.tray().startFactory();
    await vi.waitFor(() => expect(shell.trayState).toMatchObject({ health: "running", busy: null }));
    await vi.waitFor(() => expect(shell.statusWindow()).toBeUndefined());
  });

  it("follows the studio's health", async () => {
    let up = true;
    let docker = 0;
    const shell = await open({ gateway: () => (up ? SAME_BUILD : null), docker: () => ({ code: docker }) });
    up = false;
    await vi.advanceTimersByTimeAsync(15_000);
    await vi.waitFor(() => expect(shell.trayState.health).toBe("stopped"));
    docker = 1;
    await vi.advanceTimersByTimeAsync(15_000);
    await vi.waitFor(() => expect(shell.trayState.health).toBe("unreachable"));
    up = true;
    await vi.advanceTimersByTimeAsync(15_000);
    await vi.waitFor(() => expect(shell.trayState.health).toBe("running"));
  });

  it("does not call the studio stopped while its database is away", async () => {
    let waiting = false;
    const shell = await open({ gateway: () => SAME_BUILD, waiting: () => waiting });
    waiting = true;
    await vi.advanceTimersByTimeAsync(15_000);
    await vi.waitFor(() => expect(shell.trayState.health).toBe("recovering"));
    waiting = false;
    await vi.advanceTimersByTimeAsync(15_000);
    await vi.waitFor(() => expect(shell.trayState.health).toBe("running"));
  });

  it("can stop the studio before it quits", async () => {
    const shell = await open();
    shell.tray().quitAndStop();
    await vi.waitFor(() => expect(shell.app.quit).toHaveBeenCalled());
    expect(shell.dockerCalls.at(-1)).toContain("stop");
  });

  it("shows the status window, and only one", async () => {
    const shell = await open();
    shell.tray().showStatus();
    const status = shell.statusWindow()!;
    status.hide();
    shell.tray().showStatus();
    expect(status.visible).toBe(true);
  });

  it("starts with Windows only when the person asks, in the installed app", async () => {
    const shell = await installed({ gateway: running });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
    expect(shell.tray().isAutoStartEnabled()).toBe(false);
    shell.tray().setAutoStart(true);
    expect(shell.tray().isAutoStartEnabled()).toBe(true);
    expect(shell.app.setLoginItemSettings).toHaveBeenCalledWith(
      expect.objectContaining({ name: "com.thestudio.console", args: ["--hidden"], openAtLogin: true }),
    );
  });

  it("does not touch Windows' start list from a developer's copy", async () => {
    const shell = await open();
    shell.tray().setAutoStart(true);
    expect(shell.app.setLoginItemSettings).not.toHaveBeenCalled();
    expect(shell.tray().isAutoStartEnabled()).toBe(false);
  });
});

it("needs no tray or Docker for the browser tests, and quits with its window", async () => {
  const shell = await launch({ env: { ELECTRON_DEV: "1", ELECTRON_E2E: "1" }, gateway: () => null });
  await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBe(DEV));
  expect(shell.dockerCalls).toEqual([]);
  shell.consoleWindow()!.close();
  shell.app.emit("activate");
  expect(shell.consoleWindow()).toBeDefined();
  shell.app.emit("window-all-closed");
  expect(shell.app.quit).toHaveBeenCalled();
});

describe("the logs", () => {
  it("keeps what the console's server says, masked and in a file of its own", async () => {
    const shell = await installed({ gateway: running, configured: "POSTGRES_PASSWORD=a-very-own-password\n" });
    await vi.waitFor(() => expect(shell.servers).toHaveLength(1));
    const [server] = shell.servers as unknown as { stdout: { emit: (name: string, chunk?: Buffer) => void }; env: Record<string, string> }[];
    server.stdout.emit("data", Buffer.from("ready with a-very-own-"));
    server.stdout.emit("data", Buffer.from(`password and ${server.env.MISSION_CONTROL_DESKTOP_TOKEN}\nlast words`));
    server.stdout.emit("end");
    expect(shell.log("console-server")).toMatch(/^\S+Z ready with \[hidden\] and \[hidden\]\n\S+Z last words\n$/);
    expect(shell.log()).toContain(`theStudio Console ${VERSION} started`);
  });

  it("shortens the log that an older version let grow", async () => {
    const shell = await installed({
      gateway: running,
      before: (data) => {
        fs.mkdirSync(path.join(data, "Logs"), { recursive: true });
        fs.writeFileSync(path.join(data, "Logs", "factory.log"), "an old line\n".repeat(600_000));
      },
    });
    expect(fs.statSync(path.join(shell.data, "Logs", "factory.log")).size).toBeLessThan(5 * 1024 * 1024);
    expect(shell.log()).toMatch(/an old line\n\S+Z theStudio Console \S+ started/);
  });
});

describe("the support file", () => {
  it("is saved with the downloads, also with the studio down, and holds no key or folder name", async () => {
    const key = "invented-provider-key-000";
    const shell = await installed({
      configured: `ANTHROPIC_API_KEY=${key}\nGEMINI_MODEL=The Lantern Keeper\n`,
      gateway: running,
      docker: (args) => (args.includes("logs") ? { code: 0, output: 'redis-1  | 1:M 26 Dec 2026 # Out Of Memory "The Lantern Keeper"\n' } : undefined),
    });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
    const made = (await shell.invoke(IPC_CHANNELS.DIAGNOSTICS_GENERATE)) as { path: string; contents: { name: string; missing: string | null }[] };
    expect(path.dirname(made.path)).toBe(shell.paths.downloads);
    const files = await unzipTexts(fs.readFileSync(made.path));
    const text = Object.values(files).join("\n");
    expect(text).not.toContain(key);
    expect(text).not.toContain("Lantern");
    expect(text).not.toContain(shell.data);
    expect(files["service-logs.txt"]).toContain("redis: out of memory");
    expect(files["app-log.txt"]).toContain(`theStudio Console ${VERSION} started`);
    expect(made.contents.filter(({ missing }) => missing).map(({ name }) => name)).toEqual(["health.json", "studio.json"]);
    expect(shell.log()).toContain("made a support file");
  });
});

describe("Windows notifications", () => {
  const disk: HealthItem = { id: "disk", area: "disk", state: "warning", title: "The disk is nearly full", detail: "3 GB left.", fix: "Delete films.", since: null };
  const states = (state: string) =>
    ({ docker: "running", services: [{ service: "redis", label: "The queue", state, detail: null }] }) as ServiceStates;
  const minutes = (count: number) => vi.advanceTimersByTimeAsync(count * 60_000);

  /** Time that also moves the clock the app looks at. */
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["setTimeout", "setInterval", "clearTimeout", "clearInterval", "Date"], shouldAdvanceTime: true });
  });

  it("tells of trouble once, and a click opens the page for it", async () => {
    const shell = await installed({ gateway: running, health: () => [disk], services: () => states("running") });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
    expect(shell.app.setAppUserModelId).toHaveBeenCalledWith("com.thestudio.console");
    await minutes(8);
    expect(shell.notices.map(({ title }) => title)).toEqual(["The disk is nearly full"]);
    const window = shell.consoleWindow()!;
    window.hide();
    shell.notices[0].click();
    expect(window.visible).toBe(true);
    expect(window.sent).toContainEqual([IPC_CHANNELS.NAVIGATE, "/health"]);
    // A page that still loads would miss the message.
    window.loading = true;
    shell.tray().showWindow("/screening");
    expect(window.loads.at(-1)).toMatch(/^http:\/\/localhost:\d+\/screening$/);
  });

  it("does not take a studio that the person stopped for trouble, but one that stops by itself", async () => {
    let up = true;
    const shell = await installed({
      gateway: () => (up ? SAME_BUILD : null), services: () => states(up ? "running" : "stopped"),
      docker: (args) => {
        if (args.at(-1) === "stop") up = false;
        if (args.includes("up")) up = true;
        return undefined;
      },
    });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
    shell.tray().stopFactory();
    await minutes(15);
    expect(shell.notices).toEqual([]);
    shell.tray().startFactory();
    await vi.waitFor(() => expect(shell.trayState).toMatchObject({ health: "running", busy: null }));
    await minutes(5);
    up = false;
    await minutes(8);
    expect(shell.notices.map(({ title }) => title)).toEqual(["The queue has stopped"]);
  });

  it("can be switched off by the console", async () => {
    const shell = await installed({ gateway: running, health: () => [disk] });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
    expect(await shell.invoke(IPC_CHANNELS.NOTIFICATIONS)).toBe(true);
    expect(await shell.invoke(IPC_CHANNELS.NOTIFICATIONS, false)).toBe(false);
    expect(await shell.invoke(IPC_CHANNELS.NOTIFICATIONS, "yes")).toBe(false);
    await minutes(8);
    expect(shell.notices).toEqual([]);
  });
});

describe("the certificates of the database and the queue", () => {
  const withDaysLeft = (days: number) => (data: string) => {
    for (const bundle of TLS_BUNDLES) {
      writeBundle(path.join(data, "tls"), bundle, createTlsBundle(bundle, Date.now() - (CERT_DAYS - days) * 86_400_000));
    }
  };
  const left = (data: string) => daysLeft(path.join(data, "tls"), Date.now());
  const agents = (ids: string[]) => ({ agents: [{ active_production_ids: ids }], runtime: { db_ready: true } });

  it("are renewed soon after the start when the studio is idle", async () => {
    const shell = await installed({ gateway: running, agents: agents([]), before: withDaysLeft(40) });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
    await vi.advanceTimersByTimeAsync(6 * 60_000);
    await vi.waitFor(() => expect(shell.log()).toContain("the new certificates are in use"));
    expect(left(shell.data)).toBeGreaterThan(800);
    await vi.waitFor(() => expect(shell.trayState.busy).toBeNull());
  });

  it("wait while a production is being worked on", async () => {
    const shell = await installed({ gateway: running, agents: agents(["prod-1"]), before: withDaysLeft(40) });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
    await vi.advanceTimersByTimeAsync(3 * 60 * 60_000);
    expect(left(shell.data)).toBeLessThan(41);
    expect(shell.dockerCalls.some((args) => args.includes("restart"))).toBe(false);
  });

  it("are replaced at the start when they ended while the PC was off", async () => {
    const shell = await installed({ before: withDaysLeft(-5) });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
    const compose = shell.dockerCalls.filter((args) => args[0] === "compose" && !args.includes("rm")).map((args) => (args.includes("up") ? "up" : args.at(-1)));
    expect(compose).toEqual(["stop", "up"]);
    expect(left(shell.data)).toBeGreaterThan(800);
  });
});

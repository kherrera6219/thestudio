// @vitest-environment node
import fs from "fs";
import path from "path";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { IPC_CHANNELS, type PcHealth } from "../app/lib/electron-bridge";
import type { HealthItem, ServiceStates } from "./health-source";
import { COMMIT, launch, SAME_BUILD, shutDown, VERSION, type Options } from "./test/shell";
import { unzipTexts } from "./test/unzip";
import { TLS_BUNDLES, CERT_DAYS, createTlsBundle, writeBundle } from "./tls-certs";
import { daysLeft } from "./tls-renewal";
import { SETUP_WIZARD_CHANNELS, STARTING_WINDOW_ACTIONS } from "./wizard-ipc-channels";

const DEV = "http://localhost:3200";
const running = () => SAME_BUILD;

/** The app as a developer runs it: a tray, and a studio that is already up. */
async function open(options: Options = {}) {
  const shell = await launch({ env: { ELECTRON_DEV: "1" }, gateway: running, ...options });
  await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBe(DEV));
  shell.consoleWindow()!.emit("ready-to-show");
  return shell;
}

/** The installed app on a PC where it ran before, with the studio stopped. */
const installed = (options: Options = {}) =>
  launch({ packaged: true, configured: "ANTHROPIC_API_KEY=\n", ...options });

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
    for (const channel of [IPC_CHANNELS.APP_PLATFORM, IPC_CHANNELS.FS_SHOW_OPEN, IPC_CHANNELS.DIAGNOSTICS_GENERATE]) {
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
    await vi.waitFor(() => expect(shell.consoleWindow()).toBeDefined());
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

  it("passes the choice in a file window back to the page", async () => {
    const shell = await open();
    expect(await shell.invoke(IPC_CHANNELS.FS_SHOW_OPEN)).toEqual(["/picked"]);
    expect(await shell.invoke(IPC_CHANNELS.FS_SHOW_SAVE)).toBeNull();
  });
});

describe("starting the installed app", () => {
  const keys = { gemini: "", openai: "", anthropic: "sk-ant-first-run" };

  it("sets up a new PC: asks for a key, downloads the images, starts the services", async () => {
    const shell = await launch({ packaged: true });
    await vi.waitFor(() => expect(shell.wizard()).toBeDefined());
    shell.ipcMain.emit(SETUP_WIZARD_CHANNELS.SUBMIT, {}, keys);
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toMatch(/^http:\/\/localhost:\d+$/));

    expect(shell.wizard()).toBeUndefined();
    expect(shell.statusWindow()).toBeUndefined();
    expect(shell.trayState).toMatchObject({ health: "running", busy: null });
    const pulled = shell.dockerCalls.filter(([command]) => command === "pull");
    expect(pulled).toHaveLength(6);
    expect(pulled.every(([, image]) => image.endsWith(`:v${VERSION}`))).toBe(true);
    expect(shell.dockerCalls.at(-1)).toContain("up");
    // The key is kept, but not as readable text.
    expect(shell.envFile()).toContain(`FACTORY_IMAGE_TAG=v${VERSION}`);
    expect(shell.envFile() + shell.log()).not.toContain(keys.anthropic);
  });

  it("gives an older installation the passwords it lacks before it starts the services", async () => {
    const shell = await installed({ configured: "POSTGRES_PASSWORD=CHANGE_ME_local_dev_postgres_password_32chars\n" });
    await vi.waitFor(() => expect(shell.dockerCalls.at(-1)).toContain("up"));
    expect(shell.envFile()).toMatch(/^POSTGRES_PASSWORD=[0-9a-f]{64}$/m);
    expect(shell.envFile()).toMatch(/^POSTGRES_APP_PASSWORD=[0-9a-f]{64}$/m);
    expect(shell.log()).toMatch(/new random passwords for: .*POSTGRES_PASSWORD/);
    const password = /^POSTGRES_PASSWORD=(.*)$/m.exec(shell.envFile())![1];
    expect(shell.log()).not.toContain(password);
  });

  it("brings an older installation's settings up to date, and names the ones it can't use", async () => {
    const old = fs.readFileSync(path.join(__dirname, "../../../tests/fixtures/installed/backend-2.3.0.env"), "utf-8");
    const shell = await installed({ configured: `${old}STUDIO_COMPARE_TAKES=x\nSTUDIO_MONTLY_CAP_USD=5\n` });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
    expect(shell.dockerCalls.some((args) => args.includes("up") && !args.includes("postgres"))).toBe(true);
    expect(shell.envFile()).toMatch(/^ENVIRONMENT=desktop$/m);
    expect(shell.envFile()).toMatch(/^POSTGRES_PASSWORD=invented-postgres-password$/m);
    expect(shell.log()).toMatch(/new settings with their default: .*STUDIO_JOB_LEASE_SECONDS/);
    expect(shell.log()).toMatch(/taken out: .*APPROVAL_TTL_SECONDS/);
    expect(shell.log()).toContain('setting STUDIO_COMPARE_TAKES is "x": it must be one of off, sample, all');
    expect(shell.log()).toContain("Did you mean STUDIO_MONTHLY_CAP_USD?");
    // Not in the copy of the old file either.
    const copy = fs.readFileSync(path.join(shell.data, `backend.env.before-${VERSION}`), "utf-8");
    expect(copy).toContain("invented-postgres-password");
    expect(copy + shell.log()).not.toContain("invented-mission-control-admin-key");
    await vi.waitFor(() => expect(shell.servers[0]?.env.ENVIRONMENT).toBe("desktop"));
  });

  it("starts with the old settings when they can't be brought up to date, and says so", async () => {
    const write = fs.writeFileSync;
    vi.spyOn(fs, "writeFileSync").mockImplementation((file, data, options) => {
      if (String(file).includes(".before-")) throw new Error("the disk is full");
      write(file, data, options);
    });
    const shell = await installed();
    await vi.waitFor(() => expect(shell.dockerCalls.at(-1)).toContain("up"));
    expect(shell.dialogs[0]).toMatchObject({ title: "The settings file was not updated" });
    expect(shell.log()).toContain("could not bring the settings file up to date: the disk is full");
    vi.restoreAllMocks();
  });

  it("quits when the person closes the first window without a key", async () => {
    const shell = await launch({ packaged: true });
    await vi.waitFor(() => expect(shell.wizard()).toBeDefined());
    shell.ipcMain.emit(SETUP_WIZARD_CHANNELS.QUIT, {});
    await vi.waitFor(() => expect(shell.app.quit).toHaveBeenCalled());
    expect(fs.existsSync(path.join(shell.data, "backend.env"))).toBe(false);
  });

  it("shows how the start is going, with buttons that work, instead of a console with no studio", async () => {
    let ready = false;
    const shell = await installed({ gateway: () => (ready ? SAME_BUILD : null) });
    await vi.waitFor(() => expect(shell.log()).toContain("Waiting for services"));
    const status = shell.statusWindow()!;
    shell.ipcMain.emit(STARTING_WINDOW_ACTIONS.OPEN_LOGS, {});
    expect(shell.shell.openPath).toHaveBeenCalledWith(path.join(shell.data, "Logs"));
    shell.ipcMain.emit(STARTING_WINDOW_ACTIONS.HIDE, {});
    expect(status.visible).toBe(false);

    shell.app.emit("second-instance");
    expect(status.visible).toBe(true);
    expect(shell.consoleWindow()).toBeUndefined();
    status.webContents.emit("did-finish-load");
    expect(status.sent.at(-1)?.[1]).toMatchObject({ step: "health" });

    ready = true;
    await vi.advanceTimersByTimeAsync(3000);
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
    expect(shell.servers).toHaveLength(1);
  });

  it("gives up on services that never answer", async () => {
    const shell = await installed({ gateway: () => null, answer: () => 0 });
    await vi.waitFor(() => expect(shell.log()).toContain("Waiting for services"));
    const now = Date.now;
    vi.spyOn(Date, "now").mockImplementation(() => now() + 21 * 60_000);
    await vi.advanceTimersByTimeAsync(3000);
    await vi.waitFor(() => expect(shell.dialogs.at(-1)?.title).toBe("theStudio could not start"));
    await vi.waitFor(() => expect(shell.shell.openPath).toHaveBeenCalledWith(path.join(shell.data, "Logs")));
  });

  it.each([
    [true, "theStudio runs on Docker Desktop, which is not installed.", [0, 1, 2]],
    [false, "Docker Desktop is installed but not running.", [0, 1]],
  ])("explains what to do without Docker (missing: %s)", async (missing, message, presses) => {
    const shell = await installed({
      docker: ([command]) => (command === "version" ? { code: 1, missing } : undefined),
      answer: ({ title }) => (title === "Docker Desktop required" ? presses.shift()! : 2),
    });
    await vi.waitFor(() => expect(shell.app.quit).toHaveBeenCalled());
    expect(shell.dialogs[0].message).toBe(message);
    expect(shell.shell.openExternal).toHaveBeenCalledTimes(missing ? 1 : 0);
    expect(shell.dockerCalls.every(([command]) => command === "version")).toBe(true);
    expect(shell.consoleWindow()).toBeUndefined();
  });

  it("uses images of this build that are already on the PC", async () => {
    const labels = JSON.stringify({ "org.opencontainers.image.version": VERSION });
    const shell = await installed({
      docker: (args) =>
        args[1] === "inspect" && args.at(-1)!.endsWith(":latest") ? { code: 0, output: `2026-12-01T00:00:00Z ${labels}` } : undefined,
    });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
    expect(shell.dockerCalls.filter(([command]) => command === "pull")).toEqual([]);
    expect(shell.dockerCalls.filter(([command]) => command === "tag")).toHaveLength(6);
  });

  it("does not run images of another build when the right ones cannot be downloaded", async () => {
    const shell = await installed({
      docker: (args) => {
        if (args[1] === "inspect") return { code: 0, output: '2026-12-01T00:00:00Z {"org.opencontainers.image.version":"2.3.0"}' };
        return args[0] === "pull" ? { code: 1, output: "manifest unknown" } : undefined;
      },
      answer: () => 1,
    });
    await vi.waitFor(() => expect(shell.dialogs.at(-1)?.title).toBe("theStudio could not start"));
    expect(shell.log()).toMatch(/not used: \S+ is 2\.3\.0/);
    expect(shell.log()).toContain("manifest unknown");
    expect(shell.dockerCalls.some((args) => args.includes("up"))).toBe(false);
  });

  describe("of a release", () => {
    const image = (service: string, digit: string) =>
      ({ service, image: `ghcr.io/kherrera6219/thestudio-${service}`, digest: `sha256:${digit.repeat(64)}` });
    const manifest = { format: 1, version: VERSION, commit: COMMIT, images: [image("orchestrator", "a"), image("dashboard", "b")] };
    const refs = manifest.images.map(({ image: name, digest }) => `${name}@${digest}`);

    it("fetches the right image when the one on the PC has the name but not the fingerprint", async () => {
      const labels = JSON.stringify({ "org.opencontainers.image.version": VERSION });
      const pulled = new Set([refs[0]]);
      const shell = await installed({
        manifest,
        docker: (args) => {
          if (args[0] === "pull") pulled.add(args[1]);
          if (args[1] !== "inspect") return undefined;
          // Under its tag there is an image that even says it is this build.
          const ref = args.at(-1)!;
          return ref.includes("@") ? { code: pulled.has(ref) ? 0 : 1 } : { code: 0, output: `2026-12-01T00:00:00Z ${labels}` };
        },
      });
      await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
      expect(shell.dockerCalls.filter(([command]) => command === "pull")).toEqual([["pull", refs[1]]]);
      const overlay = path.join(shell.data, "images.json");
      expect(shell.dockerCalls.find((args) => args.includes("up"))).toContain(overlay);
      expect(fs.readFileSync(overlay, "utf-8")).toContain(refs[1]);
    });

    it("starts nothing when the list was changed", async () => {
      const shell = await installed({ manifest, damaged: true, answer: () => 1 });
      await vi.waitFor(() => expect(shell.dialogs.at(-1)?.title).toBe("theStudio could not start"));
      expect(shell.log()).toMatch(/list of services is damaged/);
      expect(shell.dockerCalls.some((args) => args.includes("up") || args[0] === "pull")).toBe(false);
    });
  });

  it("shows how fast a download goes", async () => {
    let time = 0;
    vi.spyOn(Date, "now").mockImplementation(() => (time += 1000));
    const shell = await installed({
      pullLines: ["e387034c44c5: Downloading [=====> ] 10MB/40MB", "Status: Downloaded newer image"],
    });
    const status = shell.statusWindow()!;
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
    expect(shell.log()).toContain("Downloaded newer image");
    const updates = status.sent.map(([, update]) => update);
    expect(updates).toContainEqual(expect.objectContaining({
      imageProgress: "Image 1 of 6 (25%)",
      bytesProgress: "10.0 MB / 40.0 MB",
      throughput: expect.stringMatching(/MB\/s$/) as string,
    }));
  });

  it("says when the services did not start", async () => {
    const shell = await installed({
      docker: (args) => (args.includes("up") ? { code: 1, output: "port is already allocated" } : undefined),
      answer: () => 1,
    });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
    expect(shell.dialogs.map(({ title }) => title)).toEqual(["theStudio could not start"]);
    expect(shell.trayState.health).toBe("starting");
  });

  it("starts in the tray with Windows, with no window", async () => {
    const shell = await installed({ hidden: true, gateway: running });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
    shell.consoleWindow()!.emit("ready-to-show");
    expect(shell.consoleWindow()!.visible).toBe(false);
  });

  it("leaves a second copy to the first", async () => {
    const shell = await launch({ secondCopy: true, gateway: running, env: { ELECTRON_DEV: "1" } });
    expect(shell.app.quit).toHaveBeenCalled();
  });

  it("tells a developer to start the stack", async () => {
    const shell = await open({ gateway: () => null, answer: () => 1 });
    expect(shell.dialogs[0].message).toContain("make up");
    expect(shell.dockerCalls).toEqual([]);
  });
});

describe("services from another build", () => {
  const old = { version: "2.3.0" };
  const agents = (ids: string[]) => ({ agents: [{ active_production_ids: ids }], runtime: { db_ready: true } });

  it("replaces them without asking when the studio is idle", async () => {
    let answers = 0;
    const shell = await installed({ gateway: () => (answers++ ? SAME_BUILD : old), agents: agents([]) });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
    expect(shell.dockerCalls.some((args) => args.includes("up"))).toBe(true);
    expect(shell.dialogs).toEqual([]);
  });

  it.each([
    ["is working", agents(["prod-1"]), "working on a production"],
    ["cannot tell", undefined, "could not tell"],
  ])("leaves them alone until the person agrees when the studio %s", async (_case, answer, words) => {
    const shell = await installed({ gateway: () => old, agents: answer, answer: () => 0 });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
    expect(shell.dialogs).toHaveLength(1);
    expect(shell.dialogs[0].message).toContain(words);
    expect(shell.dockerCalls).toEqual([]);
  });

  it("also asks while their database is away", async () => {
    const shell = await installed({ gateway: () => old, waiting: () => true, answer: () => 0 });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
    expect(shell.dialogs).toHaveLength(1);
    expect(shell.dockerCalls).toEqual([]);
    expect(shell.trayState.health).toBe("recovering");
  });

  it("warns when an update did not change them", async () => {
    const shell = await installed({ gateway: () => old, answer: () => 1 });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
    expect(shell.dialogs.at(-1)).toMatchObject({ title: "The services do not match the app" });
    expect(shell.dialogs.at(-1)!.detail).toContain("2.3.0");
  });
});

describe("an update that did not work", () => {
  const state = {
    format: 1, phase: "went_back", from: { version: "2.3.0", commit: "" }, to: { version: VERSION, commit: "" }, database: "ulr",
    copy: "ulr_before_update_1", failed: "ulr_failed_update_1", copyMade: true, startedAt: "2026-12-26T00:00:00Z", tries: 1,
    reason: "The new version's services did not start.", notes: [],
  };
  const after = (options: Parameters<typeof installed>[0]) => installed({
    ...options,
    before: (data: string) => {
      fs.mkdirSync(path.join(data, "upgrade", "good"), { recursive: true });
      fs.writeFileSync(path.join(data, "upgrade", "state.json"), JSON.stringify(state));
      fs.writeFileSync(path.join(data, "upgrade", "good", "build.json"), JSON.stringify(state.from));
      fs.writeFileSync(path.join(data, "upgrade", "good", "installer.exe"), "");
    },
  });
  const older = () => ({ version: "2.3.0" });

  it("stays on the older services without replacing them", async () => {
    const shell = await after({ gateway: older, answer: () => 0 });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
    expect(shell.dialogs.map(({ title }) => title)).toEqual(["The last update did not work"]);
    expect(shell.dialogs[0].buttons).toEqual(["Stay on 2.3.0", "Try the update again", "Put the 2.3.0 app back"]);
    expect(shell.dockerCalls).toEqual([]);
  });

  it("opens the older version's installer when the person wants it back", async () => {
    const shell = await after({ gateway: older, answer: ({ title }) => (title === "The last update did not work" ? 2 : 1) });
    await vi.waitFor(() => expect(shell.app.quit).toHaveBeenCalled());
    expect(shell.shell.openPath).toHaveBeenCalledWith(path.join(shell.data, "upgrade", "good", "installer.exe"));
  });
});

describe("updates of the app", () => {
  it("answers the page, which cannot name what is installed", async () => {
    const shell = await launch();
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
    expect(await shell.invoke(IPC_CHANNELS.UPDATER_ACT, "status")).toMatchObject({ version: VERSION, release: false, check: true });
    await expect(shell.invoke(IPC_CHANNELS.UPDATER_ACT, "https://example.com/x.exe")).rejects.toThrow("unknown request");
  });
});

describe("the console's own server", () => {
  const start = async (options: Options = {}) => {
    const shell = await installed({ gateway: running, ...options });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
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
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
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
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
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
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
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
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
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
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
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
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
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
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
    await vi.advanceTimersByTimeAsync(6 * 60_000);
    await vi.waitFor(() => expect(shell.log()).toContain("the new certificates are in use"));
    expect(left(shell.data)).toBeGreaterThan(800);
    await vi.waitFor(() => expect(shell.trayState.busy).toBeNull());
  });

  it("wait while a production is being worked on", async () => {
    const shell = await installed({ gateway: running, agents: agents(["prod-1"]), before: withDaysLeft(40) });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
    await vi.advanceTimersByTimeAsync(3 * 60 * 60_000);
    expect(left(shell.data)).toBeLessThan(41);
    expect(shell.dockerCalls.some((args) => args.includes("restart"))).toBe(false);
  });

  it("are replaced at the start when they ended while the PC was off", async () => {
    const shell = await installed({ before: withDaysLeft(-5) });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy());
    const compose = shell.dockerCalls.filter(([command]) => command === "compose").map((args) => (args.includes("up") ? "up" : args.at(-1)));
    expect(compose).toEqual(["stop", "up"]);
    expect(left(shell.data)).toBeGreaterThan(800);
  });
});

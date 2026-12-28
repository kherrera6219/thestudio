// @vitest-environment node
/** main.ts: how the installed app starts the studio, also beside the services of another build. */
import fs from "fs";
import path from "path";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { installed, open, running, SLOW_START } from "./test/open-app";
import { COMMIT, launch, SAME_BUILD, shutDown, VERSION } from "./test/shell";
import { SETUP_WIZARD_CHANNELS, STARTING_WINDOW_ACTIONS } from "./wizard-ipc-channels";

vi.setConfig({ testTimeout: 30_000 });

beforeEach(() => {
  // Only the timers that wait: the rest of Node keeps its own.
  vi.useFakeTimers({ toFake: ["setTimeout", "setInterval", "clearTimeout", "clearInterval"], shouldAdvanceTime: true });
});
afterEach(shutDown);

describe("starting the installed app", () => {
  const keys = { gemini: "", openai: "", anthropic: "sk-ant-first-run" };

  it("sets up a new PC: asks for a key, downloads the images, starts the services", async () => {
    const shell = await launch({ packaged: true });
    await vi.waitFor(() => expect(shell.wizard()).toBeDefined());
    shell.ipcMain.emit(SETUP_WIZARD_CHANNELS.SUBMIT, {}, keys);
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toMatch(/^http:\/\/localhost:\d+$/), SLOW_START);

    expect(shell.wizard()).toBeUndefined();
    expect(shell.statusWindow()).toBeUndefined();
    expect(shell.trayState).toMatchObject({ health: "running", busy: null });
    const pulled = shell.dockerCalls.filter(([command]) => command === "pull");
    expect(pulled).toHaveLength(5);
    expect(pulled.every(([, image]) => image.endsWith(`:v${VERSION}`))).toBe(true);
    // What an earlier version always ran goes, once the studio is ready.
    expect(shell.dockerCalls.at(-2)).toContain("up");
    expect(shell.dockerCalls.at(-1)!.slice(-5)).toEqual(["rm", "--stop", "--force", "jaeger", "dashboard"]);
    // The key is kept, but not as readable text.
    expect(shell.envFile()).toContain(`FACTORY_IMAGE_TAG=v${VERSION}`);
    expect(shell.envFile() + shell.log()).not.toContain(keys.anthropic);
  });

  it("keeps the optional services that the settings ask for", async () => {
    const shell = await installed({ configured: "COMPOSE_PROFILES=tracing,dashboard\n" });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
    expect(shell.dockerCalls.filter(([command]) => command === "pull")).toHaveLength(6);
    expect(shell.dockerCalls.some((args) => args.includes("rm"))).toBe(false);
  });

  it("runs all the same when the optional services can't be removed", async () => {
    const shell = await installed({ docker: (args) => (args.includes("rm") ? { code: 1 } : undefined) });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
    expect(shell.trayState).toMatchObject({ health: "running" });
    expect(shell.log()).toContain("the optional services from before could not be removed");
  });

  it("gives an older installation the passwords it lacks before it starts the services", async () => {
    const shell = await installed({ configured: "POSTGRES_PASSWORD=CHANGE_ME_local_dev_postgres_password_32chars\n" });
    await vi.waitFor(() => expect(shell.dockerCalls.some((args) => args.includes("up"))).toBe(true));
    expect(shell.envFile()).toMatch(/^POSTGRES_PASSWORD=[0-9a-f]{64}$/m);
    expect(shell.envFile()).toMatch(/^POSTGRES_APP_PASSWORD=[0-9a-f]{64}$/m);
    expect(shell.log()).toMatch(/new random passwords for: .*POSTGRES_PASSWORD/);
    const password = /^POSTGRES_PASSWORD=(.*)$/m.exec(shell.envFile())![1];
    expect(shell.log()).not.toContain(password);
  });

  it("brings an older installation's settings up to date, and names the ones it can't use", async () => {
    const old = fs.readFileSync(path.join(__dirname, "../../../tests/fixtures/installed/backend-2.3.0.env"), "utf-8");
    const shell = await installed({ configured: `${old}STUDIO_COMPARE_TAKES=x\nSTUDIO_MONTLY_CAP_USD=5\n` });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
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
    await vi.waitFor(() => expect(shell.dockerCalls.some((args) => args.includes("up"))).toBe(true));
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
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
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
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
    expect(shell.dockerCalls.filter(([command]) => command === "pull")).toEqual([]);
    expect(shell.dockerCalls.filter(([command]) => command === "tag")).toHaveLength(5);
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
    const manifest = { format: 1, version: VERSION, commit: COMMIT, images: [image("orchestrator", "a"), image("render-worker", "b"), image("dashboard", "c")] };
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
      await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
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
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
    expect(shell.log()).toContain("Downloaded newer image");
    const updates = status.sent.map(([, update]) => update);
    expect(updates).toContainEqual(expect.objectContaining({
      imageProgress: "Image 1 of 5 (25%)",
      bytesProgress: "10.0 MB / 40.0 MB",
      throughput: expect.stringMatching(/MB\/s$/) as string,
    }));
  });

  it("says when the services did not start", async () => {
    const shell = await installed({
      docker: (args) => (args.includes("up") ? { code: 1, output: "port is already allocated" } : undefined),
      answer: () => 1,
    });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
    expect(shell.dialogs.map(({ title }) => title)).toEqual(["theStudio could not start"]);
    expect(shell.trayState.health).toBe("starting");
  });

  it("starts in the tray with Windows, with no window", async () => {
    const shell = await installed({ hidden: true, gateway: running });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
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
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
    expect(shell.dockerCalls.some((args) => args.includes("up"))).toBe(true);
    expect(shell.dialogs).toEqual([]);
  });

  it.each([
    ["is working", agents(["prod-1"]), "working on a production"],
    ["cannot tell", undefined, "could not tell"],
  ])("leaves them alone until the person agrees when the studio %s", async (_case, answer, words) => {
    const shell = await installed({ gateway: () => old, agents: answer, answer: () => 0 });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
    expect(shell.dialogs).toHaveLength(1);
    expect(shell.dialogs[0].message).toContain(words);
    expect(shell.dockerCalls).toEqual([]);
  });

  it("also asks while their database is away", async () => {
    const shell = await installed({ gateway: () => old, waiting: () => true, answer: () => 0 });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
    expect(shell.dialogs).toHaveLength(1);
    expect(shell.dockerCalls).toEqual([]);
    expect(shell.trayState.health).toBe("recovering");
  });

  it("warns when an update did not change them", async () => {
    const shell = await installed({ gateway: () => old, answer: () => 1 });
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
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
    await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBeTruthy(), SLOW_START);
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

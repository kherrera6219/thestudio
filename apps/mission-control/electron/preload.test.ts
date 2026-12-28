// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from "vitest";

type Listener = (event: unknown, ...args: unknown[]) => void;
const bridge = vi.hoisted(() => ({
  exposed: {} as Record<string, unknown>,
  listeners: new Map<string, Listener>(),
  ipcRenderer: {
    send: vi.fn(),
    invoke: vi.fn<(channel: string, ...args: unknown[]) => Promise<string>>(async (channel) => `answer to ${channel}`),
    on: (channel: string, listener: Listener) => bridge.listeners.set(channel, listener),
    removeListener: (channel: string, listener: Listener) => {
      if (bridge.listeners.get(channel) === listener) bridge.listeners.delete(channel);
    },
  },
}));
vi.mock("electron", () => ({
  contextBridge: { exposeInMainWorld: (name: string, api: unknown) => { bridge.exposed[name] = api; } },
  ipcRenderer: bridge.ipcRenderer,
}));

import { IPC_CHANNELS } from "../app/lib/electron-bridge";
import { SETUP_WIZARD_CHANNELS, STARTING_WINDOW_ACTIONS, STARTING_WINDOW_CHANNEL } from "./wizard-ipc-channels";

beforeEach(async () => {
  bridge.listeners.clear();
  await Promise.all([import("./preload"), import("./setup-preload"), import("./starting-preload")]);
});

describe("what a page can ask of the desktop app", () => {
  const api = () => bridge.exposed.electronAPI as NonNullable<typeof window.electronAPI>;

  it("sends each request on its own channel", async () => {
    const video = { productionId: "p", assetId: "a", name: "n" };
    api().minimizeWindow();
    api().maximizeWindow();
    api().closeWindow();
    expect(bridge.ipcRenderer.send.mock.calls).toEqual([
      [IPC_CHANNELS.WINDOW_MINIMIZE], [IPC_CHANNELS.WINDOW_MAXIMIZE], [IPC_CHANNELS.WINDOW_CLOSE],
    ]);
    expect(await api().saveVideo(video)).toBe(`answer to ${IPC_CHANNELS.VIDEO_SAVE}`);
    await api().openVideo(video);
    await api().saveExport(video);
    await api().openArtifactDir("C:\\films");
    await api().isMaximized();
    await api().getAppVersion();
    await api().getPlatform();
    await api().makeSupportFile();
    await api().notificationsEnabled(false);
    await api().secondCopy("copy");
    await api().pcHealth();
    await api().update("check");
    expect(bridge.ipcRenderer.invoke.mock.calls).toEqual([
      [IPC_CHANNELS.VIDEO_SAVE, video],
      [IPC_CHANNELS.VIDEO_OPEN, video],
      [IPC_CHANNELS.EXPORT_SAVE, video],
      [IPC_CHANNELS.SHELL_OPEN_ARTIFACT_DIR, "C:\\films"],
      [IPC_CHANNELS.WINDOW_IS_MAXIMIZED],
      [IPC_CHANNELS.UPDATER_GET_VERSION],
      [IPC_CHANNELS.APP_PLATFORM],
      [IPC_CHANNELS.DIAGNOSTICS_GENERATE],
      [IPC_CHANNELS.NOTIFICATIONS, false],
      [IPC_CHANNELS.BACKUP_SECOND_COPY, "copy"],
      [IPC_CHANNELS.HEALTH_PC],
      [IPC_CHANNELS.UPDATER_ACT, "check"],
    ]);
  });

  it("hears about the window's size until it stops listening, and never gets Electron's event", () => {
    const heard = vi.fn();
    const stop = api().onWindowStateChange(heard);
    bridge.listeners.get(IPC_CHANNELS.WINDOW_STATE_CHANGED)!({ sender: "electron" }, true);
    expect(heard.mock.calls).toEqual([[true]]);
    stop();
    expect(bridge.listeners.has(IPC_CHANNELS.WINDOW_STATE_CHANGED)).toBe(false);
  });

  it("hears which page to open until it stops listening", () => {
    const heard = vi.fn();
    const stop = api().onNavigate(heard);
    bridge.listeners.get(IPC_CHANNELS.NAVIGATE)!({ sender: "electron" }, "/screening");
    expect(heard.mock.calls).toEqual([["/screening"]]);
    stop();
    expect(bridge.listeners.has(IPC_CHANNELS.NAVIGATE)).toBe(false);
  });
});

it("lets the first-run window send the keys or quit, and nothing else", () => {
  const api = bridge.exposed.setupWizardAPI as { submit: (keys: object) => void; quit: () => void };
  expect(Object.keys(api)).toEqual(["submit", "quit"]);
  api.submit({ gemini: "key" });
  api.quit();
  expect(bridge.ipcRenderer.send.mock.calls).toEqual([
    [SETUP_WIZARD_CHANNELS.SUBMIT, { gemini: "key" }], [SETUP_WIZARD_CHANNELS.QUIT],
  ]);
});

it("tells the status window how the start is going", () => {
  const api = bridge.exposed.startingAPI as {
    onStatus: (listener: (update: unknown) => void) => void; openLogs: () => void; hide: () => void;
  };
  const heard = vi.fn();
  api.onStatus(heard);
  bridge.listeners.get(STARTING_WINDOW_CHANNEL)!({}, { step: "images" });
  expect(heard.mock.calls).toEqual([[{ step: "images" }]]);
  api.openLogs();
  api.hide();
  expect(bridge.ipcRenderer.send.mock.calls).toEqual([
    [STARTING_WINDOW_ACTIONS.OPEN_LOGS], [STARTING_WINDOW_ACTIONS.HIDE],
  ]);
});

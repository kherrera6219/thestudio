/** The small window that shows how a start or an update goes. */
import path from "path";
import { BrowserWindow, ipcMain } from "electron";

import { STARTUP_STEPS, overallProgress, type StartupStepId } from "./factory-stack";
import { logLine, openLogs } from "./logs";
import type { StatusUpdate } from "./starting-preload";
import { STARTING_WINDOW_ACTIONS, STARTING_WINDOW_CHANNEL } from "./wizard-ipc-channels";

let statusWindow: BrowserWindow | null = null;
let lastStatus: StatusUpdate = {};

export function showStatusWindow(): void {
  if (statusWindow && !statusWindow.isDestroyed()) {
    statusWindow.show();
    statusWindow.focus();
    return;
  }
  statusWindow = new BrowserWindow({
    width: 560,
    height: 520,
    resizable: false,
    frame: false,
    title: "theStudio — Status",
    backgroundColor: "#0d1117",
    webPreferences: {
      preload: path.join(__dirname, "starting-preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  void statusWindow.loadFile(path.join(__dirname, "starting.html"));
  statusWindow.webContents.once("did-finish-load", () => {
    // Replay the latest state so a window reopened from the tray is current.
    statusWindow?.webContents.send(STARTING_WINDOW_CHANNEL, { ...lastStatus, steps: STARTUP_STEPS });
  });
  statusWindow.on("closed", () => {
    statusWindow = null;
  });
}

export function hideStatusWindow(): void {
  if (statusWindow && !statusWindow.isDestroyed()) {
    statusWindow.close();
  }
  statusWindow = null;
}

export function report(update: StatusUpdate): void {
  if (update.log) logLine(update.log);
  lastStatus = { ...lastStatus, ...update, log: undefined };
  statusWindow?.webContents.send(STARTING_WINDOW_CHANNEL, { ...update, steps: STARTUP_STEPS });
}

export function stepReport(step: StartupStepId, detail: string, fraction = 0, log?: string): void {
  report({ step, detail, progress: overallProgress(step, fraction), log: log ?? detail, failed: false });
}

/** For a new start: nothing of the last one is shown again. */
export function forgetLastStatus(): void {
  lastStatus = {};
}

export function listenToStatusWindow(): void {
  ipcMain.on(STARTING_WINDOW_ACTIONS.OPEN_LOGS, () => openLogs());
  ipcMain.on(STARTING_WINDOW_ACTIONS.HIDE, () => statusWindow?.hide());
}

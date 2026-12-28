/** The console's window. */
import path from "path";
import { BrowserWindow, dialog, Notification } from "electron";

import { IPC_CHANNELS } from "../app/lib/electron-bridge";
import { desktop, quit } from "./desktop-state";
import { recordProcessIncident } from "./diagnostics";
import { startEmbeddedServer } from "./embedded-server";
import { isDev, isE2E, startHidden } from "./identity";
import { logLine, openLogs } from "./logs";
import { showStatusWindow } from "./status-window";

const NEXT_DEV_PORT = 3200; // Match next dev --port in package.json
let trayHintShown = false;

export function showMainWindow(route?: string): void {
  if (!desktop.window && desktop.startingUp) {
    showStatusWindow();
    return;
  }
  if (!desktop.window) {
    wantedRoute = route;
    void createWindow().then(() => showMainWindow());
    return;
  }
  if (desktop.window.isMinimized()) desktop.window.restore();
  desktop.window.show();
  desktop.window.focus();
  if (!route) return;
  // A page that is still loading would not hear it, and there may be none yet.
  if (!desktop.window.webContents.getURL()) wantedRoute = route;
  else if (desktop.window.webContents.isLoading()) void desktop.window.loadURL(`${desktop.consoleUrl}${route}`).catch(() => undefined);
  else desktop.window.webContents.send(IPC_CHANNELS.NAVIGATE, route);
}

/** The page a click on a notification asked for before there was a window to show it in. */
let wantedRoute: string | undefined;

/** A page that does not load is tried once more; after that, and after a crash, the person decides. */
function recoverFromTrouble(window: BrowserWindow, appUrl: string): void {
  const usable = () => desktop.window !== null && !desktop.window.isDestroyed();
  let loadRetries = 0;

  const reload = (what: string) => {
    if (!usable()) return;
    void desktop.window!.loadURL(appUrl).catch((error) => logLine(`${what} failed: ${String(error)}`));
  };

  const askToReload = async (question: { title: string; message: string; detail: string }, what: string) => {
    if (isE2E || !usable()) return;
    const { response } = await dialog.showMessageBox(desktop.window!, {
      type: "error",
      ...question,
      buttons: ["Reload console", "Open Logs Folder", "Quit"],
      defaultId: 0,
      cancelId: 2,
      noLink: true,
    });
    if (response === 0) {
      loadRetries = 0;
      reload(what);
    }
    if (response === 1) openLogs();
    if (response === 2) quit();
  };

  window.webContents.on("did-finish-load", () => {
    loadRetries = 0;
  });
  window.webContents.on("did-fail-load", (_event, errorCode, errorDescription, validatedURL, isMainFrame) => {
    if (!isMainFrame || errorCode === -3 || desktop.isQuitting) return;
    logLine(`renderer did-fail-load (${errorCode}): ${errorDescription} [${validatedURL}]`);
    recordProcessIncident("did-fail-load", { errorCode, errorDescription, validatedURL });
    if (loadRetries < 1) {
      loadRetries += 1;
      setTimeout(() => {
        if (!desktop.isQuitting) reload("retry loadURL");
      }, 1_500);
      return;
    }
    void askToReload({
      title: "theStudio Console failed to load",
      message: "The interface could not load from the local server.",
      detail: `${errorDescription} (code ${errorCode})`,
    }, "manual reload");
  });

  window.webContents.on("render-process-gone", (_event, details) => {
    if (desktop.isQuitting || details.reason === "clean-exit") return;
    logLine(`render-process-gone: reason=${details.reason} exitCode=${details.exitCode}`);
    recordProcessIncident("render-process-gone", { reason: details.reason, exitCode: details.exitCode });
    void askToReload({
      title: "theStudio Console crashed",
      message: "The console window stopped unexpectedly.",
      detail: `Reason: ${details.reason} (exit code ${details.exitCode}).`,
    }, "reload after renderer crash");
  });
}

export async function createWindow(): Promise<void> {
  desktop.window = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1024,
    minHeight: 640,
    show: false,
    // 7A — Hide native frame; ElectronTitlebar component draws its own.
    frame: false,
    // The console's page background. It is dark by default, so loading doesn't
    // flash another color.
    backgroundColor: "#151a21",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,   // Mandatory — prevents prototype-pollution attacks.
      nodeIntegration: false,   // Never enable — direct Node access in renderer is unsafe.
      sandbox: true,            // Renderer can only use contextBridge APIs.
      spellcheck: true,         // 4F — Screen reader / accessibility aid.
      plugins: false,
    },
  });

  let appUrl: string;
  try {
    appUrl = isDev ? `http://localhost:${NEXT_DEV_PORT}` : await startEmbeddedServer();
    desktop.consoleUrl = appUrl;
  } catch (error) {
    logLine(`the console could not start: ${error instanceof Error ? error.message : String(error)}`);
    dialog.showErrorBox(
      "theStudio Console could not start",
      error instanceof Error ? error.message : "Unknown error starting the embedded server.",
    );
    quit();
    return;
  }

  recoverFromTrouble(desktop.window, appUrl);

  desktop.window.once("ready-to-show", () => {
    if (!startHidden) desktop.window?.show();
  });
  void desktop.window.loadURL(`${appUrl}${wantedRoute ?? ""}`).catch((error) => {
    logLine(`loadURL failed: ${String(error)}`);
  });

  if (isDev) {
    desktop.window.webContents.openDevTools({ mode: "detach" });
  }

  desktop.window.on("maximize", () =>
    desktop.window?.webContents.send(IPC_CHANNELS.WINDOW_STATE_CHANGED, true),
  );
  desktop.window.on("unmaximize", () =>
    desktop.window?.webContents.send(IPC_CHANNELS.WINDOW_STATE_CHANGED, false),
  );

  // Operator decision (2026-09-27): closing the window keeps theStudio
  // running in the tray. Only an explicit quit ends the app.
  desktop.window.on("close", (event) => {
    if (desktop.isQuitting || isE2E || !desktop.tray) return;
    event.preventDefault();
    desktop.window?.hide();
    if (!trayHintShown && Notification.isSupported()) {
      trayHintShown = true;
      new Notification({
        title: "theStudio is still running",
        body: "Productions keep running. Use the tray icon to reopen, stop the studio, or quit.",
      }).show();
    }
  });

  desktop.window.on("closed", () => {
    desktop.window = null;
  });
}

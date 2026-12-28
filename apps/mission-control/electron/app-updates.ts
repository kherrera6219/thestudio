/** New versions of the app itself (updater.ts), with the windows and the installer they need. */
import { spawn } from "child_process";
import { app, dialog, Notification, shell } from "electron";

import { desktop, quit } from "./desktop-state";
import { currentWork } from "./gateway";
import { buildInfo, freeDiskBytes } from "./installation";
import { logLine } from "./logs";
import { showMainWindow } from "./main-window";
import updateKeys from "./update-keys.json";
import { Updater } from "./updater";

/** Tells the person about a new version, and installs it when they want that (updater.ts). */
export function createUpdater(): Updater {
  return new Updater({
    version: app.getVersion(),
    release: Boolean(buildInfo().manifest),
    dataDir: app.getPath("userData"),
    keys: updateKeys.keys,
    fetch: (url, init) => fetch(url, init),
    ask: async ({ yes, ...question }) => {
      const options = { type: "question" as const, ...question, buttons: ["Not now", yes], defaultId: 0, cancelId: 0, noLink: true };
      const { response } = desktop.window
        ? await dialog.showMessageBox(desktop.window, options) : await dialog.showMessageBox(options);
      return response === 1;
    },
    notify: (title, body) => {
      if (!Notification.isSupported()) return;
      const notice = new Notification({ title, body });
      notice.on("click", () => showMainWindow("/settings"));
      notice.show();
    },
    openPage: (url) => void shell.openExternal(url),
    isBusy: async () => (await currentWork()) !== "idle",
    // The installer closes nothing by force when the app is already on its way out.
    runInstaller: (file) => new Promise((resolve) => {
      const installer = spawn(file, ["--updated"], { detached: true, stdio: "ignore" });
      installer.once("error", (error) => resolve(error.message));
      installer.once("spawn", () => {
        installer.unref();
        resolve("");
        quit();
      });
    }),
    freeBytes: freeDiskBytes,
    log: logLine,
  });
}

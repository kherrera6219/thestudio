/** The desktop app: what it does at its start and its end. Each part has a file of its own. */
import { AUTOSTART_NAME, PRODUCT_NAME, isE2E, startHidden } from "./identity";
import { app, BrowserWindow, dialog, session, shell } from "electron";

import { createUpdater } from "./app-updates";
import { isAutoStartEnabled, setAutoStart } from "./autostart";
import { desktop, quit } from "./desktop-state";
import { recordProcessIncident } from "./diagnostics";
import { stopEmbeddedServer } from "./embedded-server";
import { isConsolePage, isWebLink } from "./links";
import { logLine, openLogs, tidyOwnLogs } from "./logs";
import { createWindow, showMainWindow } from "./main-window";
import { notifier } from "./notices";
import { answerPage } from "./page-requests";
import { SecondCopy } from "./second-copy";
import { ensureBackendReady, lookAfterCertificates, pollHealth, stopFactory } from "./services";
import { hideStatusWindow, listenToStatusWindow, showStatusWindow } from "./status-window";
import { setupTray } from "./tray";
import type { Updater } from "./updater";

const HEALTH_POLL_MS = 15_000;
const SECOND_COPY_POLL_MS = 60_000;
/** The updater itself looks for a new version once a day at most. */
const UPDATE_POLL_MS = 10 * 60_000;
const NOTICE_POLL_MS = 60_000;
const CERTIFICATE_FIRST_MS = 5 * 60_000;
const CERTIFICATE_POLL_MS = 60 * 60_000;

// Windows shows notifications only for an app that says who it is; the shortcuts that the
// installer makes carry the same name.
app.setAppUserModelId(AUTOSTART_NAME);

// Security: a window only ever shows the app's own pages. This covers every window,
// also the ones a page opens itself.
app.on("web-contents-created", (_event, contents) => {
  const openOutside = (url: string) => {
    if (!isE2E && isWebLink(url)) void shell.openExternal(url);
  };
  contents.setWindowOpenHandler(({ url }) => {
    if (isConsolePage(url, desktop.consoleUrl)) return { action: "allow" };
    openOutside(url);
    return { action: "deny" };
  });
  const keepInside = (event: Electron.Event, url: string) => {
    if (isConsolePage(url, desktop.consoleUrl)) return;
    event.preventDefault();
    openOutside(url);
  };
  contents.on("will-navigate", keepInside);
  contents.on("will-redirect", keepInside);
});

// Second launch (desktop shortcut while already in the tray): surface the
// running instance instead of starting a second copy of everything.
if (!isE2E && !app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => showMainWindow());
  tidyOwnLogs();
  logLine(`${PRODUCT_NAME} ${app.getVersion()} started`);
}

function limitPermissions(): void {
  // The console never uses the camera, the microphone or the location.
  const allowedPermissions = new Set(["clipboard-sanitized-write", "fullscreen", "notifications"]);
  session.defaultSession.setPermissionRequestHandler((contents, permission, callback) => {
    callback(allowedPermissions.has(permission) && isConsolePage(contents.getURL(), desktop.consoleUrl));
  });
  session.defaultSession.setPermissionCheckHandler((_contents, permission, origin) =>
    allowedPermissions.has(permission) && isConsolePage(origin, desktop.consoleUrl));
}

function makeTray(): void {
  desktop.tray = setupTray({
    showWindow: (route) => showMainWindow(route),
    showStatus: () => showStatusWindow(),
    openLogs,
    startFactory: () => {
      void ensureBackendReady({ interactive: true }).then((ok) => {
        if (ok) hideStatusWindow();
      });
    },
    stopFactory: () => void stopFactory(),
    isAutoStartEnabled,
    setAutoStart,
    quit,
    quitAndStop: () => void stopFactory().finally(quit),
  });
}

/** The first start of the services. False: the person chose to quit. */
async function startStudio(): Promise<boolean> {
  const backendReady = await ensureBackendReady({ interactive: !startHidden });
  if (backendReady || startHidden) {
    hideStatusWindow();
    return true;
  }
  const { response } = await dialog.showMessageBox({
    type: "error",
    title: "theStudio could not start",
    message: "theStudio's services did not start.",
    detail: "The status window and the logs folder show what happened. You can retry from the tray.",
    buttons: ["Open logs folder", "Keep in tray", "Quit"],
    defaultId: 1,
    cancelId: 2,
    noLink: true,
  });
  if (response === 0) openLogs();
  if (response === 2) quit();
  return response !== 2;
}

/** The jobs that the app does as long as it runs. */
function keepLooking(updater: Updater, backups: SecondCopy): void {
  setInterval(() => void pollHealth(), HEALTH_POLL_MS);
  setInterval(() => {
    backups.lookAfter().catch((error) => logLine(`the second copy could not be looked after: ${String(error)}`));
  }, SECOND_COPY_POLL_MS);
  // The installed studio only: a developer's stack stops and starts all day.
  if (app.isPackaged) setInterval(() => void notifier.tick(), NOTICE_POLL_MS);
  const certificates = () => {
    lookAfterCertificates().catch((error) => logLine(`could not renew the certificates: ${String(error)}`));
  };
  // Soon as well: some people have the app open for minutes, never for an hour.
  setTimeout(certificates, CERTIFICATE_FIRST_MS);
  setInterval(certificates, CERTIFICATE_POLL_MS);
  if (app.isPackaged) {
    setInterval(() => {
      updater.tick().catch((error) => logLine(`could not look for an update: ${String(error)}`));
    }, UPDATE_POLL_MS);
  }
}

app.whenReady().then(async () => {
  limitPermissions();
  listenToStatusWindow();
  const updater = createUpdater();
  const backups = new SecondCopy();
  answerPage(updater, backups);
  // Last, so that the buttons of the status window already work during a first download.
  if (!isE2E) {
    makeTray();
    if (!(await startStudio())) return;
    keepLooking(updater, backups);
  }
  desktop.startingUp = false;
  await createWindow();
});

// macOS: re-open window when dock icon is clicked and no windows are open.
app.on("activate", () => {
  if (BrowserWindow.getAllWindows().length === 0) {
    void createWindow();
  }
});

// The tray keeps the app alive with no windows open; without a tray (E2E),
// closing the last window quits as before.
app.on("window-all-closed", () => {
  if (!desktop.tray && process.platform !== "darwin") {
    app.quit();
  }
});

app.on("child-process-gone", (_event, details) => {
  logLine(`child-process-gone: type=${details.type} reason=${details.reason} exitCode=${details.exitCode}`);
  recordProcessIncident("child-process-gone", {
    type: details.type,
    reason: details.reason,
    exitCode: details.exitCode,
  });
});

app.on("before-quit", () => {
  desktop.isQuitting = true;
  stopEmbeddedServer();
  desktop.tray?.destroy();
});


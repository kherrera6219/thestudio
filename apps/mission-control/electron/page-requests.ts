/** What the console's page may ask of the desktop app. */
import fs from "fs";
import path from "path";
import { app, dialog, ipcMain, session, shell } from "electron";

import {
  IPC_CHANNELS,
  UPDATE_ACTIONS,
  type UpdateAction,
  type VideoFileResult,
} from "../app/lib/electron-bridge";
import { desktop } from "./desktop-state";
import { isConsolePage } from "./links";
import { logLine } from "./logs";
import { notifier } from "./notices";
import { readDrive, readServiceStates } from "./service-health";
import type { SecondCopy } from "./second-copy";
import { supportFile } from "./support";
import type { Updater } from "./updater";
import { clearPlaybackCopies, exportSource, playbackCopy, saveExport, saveVideo, videoSource } from "./video-files";

// Only the console's own page may use these. Another page in a frame, or one the window
// was led to, gets no answer.
const fromConsole = (event: Electron.IpcMainEvent | Electron.IpcMainInvokeEvent) =>
  event.senderFrame !== null && isConsolePage(event.senderFrame.url, desktop.consoleUrl);
const onPage = (channel: string, listener: () => void) =>
  ipcMain.on(channel, (event) => {
    if (fromConsole(event)) listener();
  });
// eslint-disable-next-line @typescript-eslint/no-explicit-any -- each handler types its own arguments
const handlePage = (channel: string, listener: (event: Electron.IpcMainInvokeEvent, ...args: any[]) => unknown) =>
  ipcMain.handle(channel, (event, ...args) => {
    if (!fromConsole(event)) throw new Error("this page may not use the desktop app");
    return listener(event, ...args);
  });

function answerWindowControls(): void {
  onPage(IPC_CHANNELS.WINDOW_MINIMIZE, () => desktop.window?.minimize());

  onPage(IPC_CHANNELS.WINDOW_MAXIMIZE, () => {
    if (desktop.window?.isMaximized()) {
      desktop.window.unmaximize();
    } else {
      desktop.window?.maximize();
    }
  });

  // The titlebar's close button follows the same rule as the window's own:
  // hide to tray, don't quit.
  onPage(IPC_CHANNELS.WINDOW_CLOSE, () => desktop.window?.close());

  handlePage(IPC_CHANNELS.WINDOW_IS_MAXIMIZED, () => desktop.window?.isMaximized() ?? false);
}

/** The folder a page asks for: an absolute path on this computer, or null. */
function askedFolder(dirPath: unknown): string | null {
  if (!dirPath || typeof dirPath !== "string") return null;
  const trimmed = dirPath.trim();
  if (!trimmed || trimmed.includes("\0") || trimmed.startsWith("\\\\") || !path.isAbsolute(trimmed)) {
    return null;
  }
  const candidate = path.resolve(trimmed);
  try {
    // For a file, the folder that holds it.
    const targetDir = fs.statSync(candidate).isFile() ? path.dirname(candidate) : candidate;
    return fs.statSync(targetDir).isDirectory() ? targetDir : null;
  } catch {
    return null;
  }
}

/** Opens a folder of the studio's own; any other is left closed. */
async function openArtifactFolder(dirPath: unknown): Promise<void> {
  const targetDir = askedFolder(dirPath);
  if (targetDir === null) return;
  const allowedRoots = [
    app.getPath("userData"),
    app.getPath("downloads"),
    app.getPath("documents"),
    process.env.MISSION_OUTPUT_ROOT || "",
    path.resolve(app.getAppPath(), "..", "..", "output"),
    path.resolve(app.getAppPath(), "..", "..", "workspaces"),
    path.resolve(process.cwd(), "output"),
    path.resolve(process.cwd(), "workspaces"),
  ]
    .filter(Boolean)
    .map((root) => path.resolve(root));
  const isAllowed = allowedRoots.some((root) => {
    const rel = path.relative(root, targetDir);
    return rel === "" || (!rel.startsWith("..") && !path.isAbsolute(rel));
  });
  if (isAllowed) await shell.openPath(targetDir);
}

function answerVideos(): void {
  // The default session carries the operator cookie and the desktop header.
  const fetchVideo = (url: string) => session.defaultSession.fetch(url, { credentials: "include" });
  const playbackFolder = path.join(app.getPath("temp"), "theStudio playback");
  void clearPlaybackCopies(playbackFolder);

  const videoResult = async (what: string, work: () => Promise<VideoFileResult>): Promise<VideoFileResult> => {
    try {
      return await work();
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      logLine(`${what} failed: ${message}`);
      return { error: message };
    }
  };

  const chooseFile = async (options: Electron.SaveDialogOptions): Promise<string | null> => {
    const choice = desktop.window
      ? await dialog.showSaveDialog(desktop.window, options)
      : await dialog.showSaveDialog(options);
    return choice.canceled ? null : choice.filePath;
  };

  handlePage(IPC_CHANNELS.EXPORT_SAVE, (_, request: unknown) =>
    videoResult("export production", async () => {
      const saved = await saveExport(exportSource(desktop.consoleUrl, request), fetchVideo, (fileName) =>
        chooseFile({
          title: "Export production",
          defaultPath: path.join(app.getPath("documents"), fileName),
          filters: [{ name: "Zip file", extensions: ["zip"] }],
        }),
      );
      return saved ? { path: saved } : { cancelled: true };
    }),
  );

  handlePage(IPC_CHANNELS.VIDEO_SAVE, (_, request: unknown) =>
    videoResult("save video", async () => {
      const saved = await saveVideo(videoSource(desktop.consoleUrl, request), fetchVideo, playbackFolder, (fileName, extension) =>
        chooseFile({
          title: "Save video",
          defaultPath: path.join(app.getPath("videos"), fileName),
          filters: [{ name: "Video", extensions: [extension.slice(1)] }],
        }),
      );
      return saved ? { path: saved } : { cancelled: true };
    }),
  );

  handlePage(IPC_CHANNELS.VIDEO_OPEN, (_, request: unknown) =>
    videoResult("open video", async () => {
      const copy = await playbackCopy(videoSource(desktop.consoleUrl, request), fetchVideo, playbackFolder);
      const problem = await shell.openPath(copy);
      return problem ? { error: `Windows could not open the video: ${problem}` } : { path: copy };
    }),
  );
}

/** Answers every request of the page. */
export function answerPage(updater: Updater, backups: SecondCopy): void {
  answerWindowControls();
  handlePage(IPC_CHANNELS.SHELL_OPEN_ARTIFACT_DIR, (_, dirPath: string) => openArtifactFolder(dirPath));
  answerVideos();
  handlePage(IPC_CHANNELS.BACKUP_SECOND_COPY, (_, action: unknown) => backups.act(action));

  handlePage(IPC_CHANNELS.HEALTH_PC, async () => {
    const [states, drive] = await Promise.all([readServiceStates(), readDrive(app.getPath("userData"))]);
    return { ...states, drive };
  });

  handlePage(IPC_CHANNELS.UPDATER_GET_VERSION, () => app.getVersion());
  handlePage(IPC_CHANNELS.UPDATER_ACT, (_, action: unknown) => {
    if (!UPDATE_ACTIONS.includes(action as UpdateAction)) throw new Error("unknown request");
    return updater.act(action as UpdateAction);
  });

  handlePage(IPC_CHANNELS.APP_PLATFORM, () => process.platform);

  handlePage(IPC_CHANNELS.DIAGNOSTICS_GENERATE, () => supportFile());

  handlePage(IPC_CHANNELS.NOTIFICATIONS, (_, enabled: unknown) => {
    if (typeof enabled === "boolean") notifier.setEnabled(enabled);
    return notifier.enabled;
  });
}

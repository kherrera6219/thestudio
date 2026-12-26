/**
 * 7E — Electron IPC bridge (renderer side).
 *
 * All renderer → main communication goes through this module. When the app
 * runs in a plain browser (no Electron), every exported function is a safe
 * no-op that returns `null` or `undefined`.
 *
 * The actual `window.electronAPI` object is injected by `electron/preload.ts`
 * via Electron's contextBridge. This file only uses browser globals — it does
 * NOT import from the `electron` package and is safe inside the Next.js build.
 *
 * IPC channel names are documented here as the authoritative list.
 * Mirror any changes in `electron/preload.ts` and `electron/main.ts`.
 */

// ── IPC channel constants ───────────────────────────────────────────────────
// Kept here so renderer code and the electron/ files share one source of truth.
export const IPC_CHANNELS = {
  // 7A — Window controls
  WINDOW_MINIMIZE: "window:minimize",
  WINDOW_MAXIMIZE: "window:maximize",
  WINDOW_CLOSE: "window:close",
  WINDOW_IS_MAXIMIZED: "window:is-maximized",
  WINDOW_STATE_CHANGED: "window:state-changed",

  // 7B — System tray
  TRAY_UPDATE: "tray:update",

  // 7C — File system dialogs
  FS_SHOW_OPEN: "fs:show-open-dialog",
  FS_SHOW_SAVE: "fs:show-save-dialog",

  // 7D — App version and updates
  UPDATER_GET_VERSION: "updater:get-version",
  UPDATER_ACT: "updater:act",

  // 7F — Shell: open artifact output directory in system file manager
  SHELL_OPEN_ARTIFACT_DIR: "shell:openArtifactDir",

  // Videos: save one to disk, or open it in the PC's own video app
  VIDEO_SAVE: "video:save",
  VIDEO_OPEN: "video:open",
  // A whole production, saved as one zip file
  EXPORT_SAVE: "production:export",

  // The second copy of the backups on another drive or in a synced folder
  BACKUP_SECOND_COPY: "backup:second-copy",

  // What Docker and the PC's drive say, also while the studio is down
  HEALTH_PC: "health:pc",

  // Misc
  APP_PLATFORM: "app:platform",

  // A9 — The support file (Local-First Error Handling Standard §18)
  DIAGNOSTICS_GENERATE: "diagnostics:generate",

  // Windows notifications: on or off, and the page that a click on one opens
  NOTIFICATIONS: "notifications:enabled",
  NAVIGATE: "navigate",
} as const;

/** A production the desktop app fetches as one zip; `name` is the file name without extension. */
export type ExportRequest = { productionId: string; name: string };
/** A video the desktop app fetches itself; `name` is the file name without extension. */
export type VideoFileRequest = { productionId: string; assetId: string; name: string };

/** `cancelled` when the person closed the save window; `error` is ready to show. */
export type VideoFileResult = { path?: string; cancelled?: boolean; error?: string };

/**
 * What a page may ask about the second copy. `choose` opens a window in which the person picks
 * the folder; a page never names one. `copy` and `bring_back` go on after the answer.
 */
export const SECOND_COPY_ACTIONS = ["status", "choose", "copy", "bring_back", "forget", "decline"] as const;
export type SecondCopyAction = (typeof SECOND_COPY_ACTIONS)[number];

export type BackupMirrorStatus = {
  folder: string | null;
  /** `away`: the drive or folder is not there right now. */
  state: "none" | "away" | "copying" | "bringing_back" | "failed" | "ok";
  /** When everything on this PC was last seen to be there too. */
  lastOkAt: string | null;
  /** When the newest backup with a second copy was made. */
  newestAt: string | null;
  error: string | null;
  /** Days without a good second copy, from the seventh on; 0 before that. */
  overdueDays: number;
  /** The person wants no second copy and no reminders. */
  declined: boolean;
  copies: number;
  /** Copies of backups that this PC does not have (any more). */
  onlyThere: number;
  broughtBack: number | null;
  progress: number | null;
};

export type ServiceState = {
  /** Compose's name of it, as in the Health page's `service:<name>`. */
  service: string;
  label: string;
  state: "running" | "starting" | "unhealthy" | "stopped" | "missing";
  detail: string | null;
};
export type ServiceStates = { docker: "running" | "stopped" | "missing"; services: ServiceState[] };
export type DriveSpace = { freeBytes: number; totalBytes: number };
/** What the desktop app sees on this PC. `drive`: the one with the studio's files. */
export type PcHealth = ServiceStates & { drive: DriveSpace | null };

/** Where the support file was saved and what is in it; `missing` says why a part is not. */
export type SupportFileResult = {
  path: string;
  contents: { name: string; about: string; missing: string | null }[];
};

/**
 * What a page may ask about updates. `download` and `install` open a window in which the person
 * agrees first; a page never says what is downloaded or installed.
 */
export const UPDATE_ACTIONS = ["status", "check", "on", "off", "download", "install", "page"] as const;
export type UpdateAction = (typeof UPDATE_ACTIONS)[number];

export type UpdateStatus = {
  /** Look for a new version once a day. */
  check: boolean;
  checkedAt: string | null;
  /** `current`: nothing newer. `ready`: downloaded and checked. `failed`: the notice was refused. */
  state: "idle" | "checking" | "current" | "available" | "downloading" | "ready" | "failed";
  version: string;
  /** False for an app that was built from source. */
  release: boolean;
  newVersion: string | null;
  /** False when the app cannot tell whether the update is genuine: then it only links to it. */
  canInstall: boolean;
  progress: number | null;
  error: string | null;
};

// ── Type declaration for contextBridge API ──────────────────────────────────
// `electron/preload.ts` exposes exactly this shape via contextBridge.
declare global {
  interface Window {
    electronAPI?: {
      // 7A — Window controls
      minimizeWindow(): void;
      maximizeWindow(): void;
      closeWindow(): void;
      isMaximized(): Promise<boolean>;
      /** Returns a cleanup function that removes the listener. */
      onWindowStateChange(cb: (maximized: boolean) => void): () => void;

      // 7B — System tray
      updateTray(payload: { activeMissions: number; status: "live" | "offline" }): void;

      // 7C — File system
      showOpenDialog(options: {
        title?: string;
        properties?: ("openFile" | "openDirectory" | "multiSelections")[];
        filters?: Array<{ name: string; extensions: string[] }>;
      }): Promise<string[] | null>;
      showSaveDialog(options: {
        title?: string;
        defaultPath?: string;
        filters?: Array<{ name: string; extensions: string[] }>;
      }): Promise<string | null>;

      // 7D — App version and updates
      getAppVersion(): Promise<string>;
      update(action: UpdateAction): Promise<UpdateStatus>;

      // 7F — Shell: open artifact directory in system file manager
      openArtifactDir(dirPath: string): Promise<void>;

      // Videos
      saveVideo(request: VideoFileRequest): Promise<VideoFileResult>;
      openVideo(request: VideoFileRequest): Promise<VideoFileResult>;
      saveExport(request: ExportRequest): Promise<VideoFileResult>;

      // The second copy of the backups
      secondCopy(action: SecondCopyAction): Promise<BackupMirrorStatus>;

      // Health
      pcHealth(): Promise<PcHealth>;

      // Misc
      getPlatform(): Promise<"darwin" | "win32" | "linux">;

      // A9 — The support file: saved on this PC, sent nowhere.
      makeSupportFile(): Promise<SupportFileResult>;

      /** Whether Windows notifications are shown; with a value, sets it first. */
      notificationsEnabled(enabled?: boolean): Promise<boolean>;
      /** A page the desktop app wants to show. Returns a cleanup function. */
      onNavigate(cb: (route: string) => void): () => void;
    };
  }
}

// ── Runtime helpers ─────────────────────────────────────────────────────────

/**
 * Returns true when rendered inside **this app's** Electron shell.
 *
 * Detected by the capability the caller actually needs — `window.electronAPI`,
 * injected by `electron/preload.ts` — rather than by sniffing the user agent
 * for "electron".
 *
 * The UA test was wrong in both directions. Any Electron-based browser (the
 * Claude desktop app, VS Code's Simple Browser, Slack, Discord) carries
 * "Electron/x.y.z" in its UA, so opening Mission Control in one made this
 * return true. `api-client` then took the desktop branch and called the API
 * gateway **directly**, bypassing the same-origin `/api/gateway` proxy that
 * attaches operator credentials — every request came back 401 (observed
 * 2026-08-04). A packaged build that ever shipped without the UA suffix would
 * fail the opposite way.
 *
 * `window.electronAPI` is present only where the preload script ran, which is
 * precisely where the Electron code paths are valid.
 */
export function isElectron(): boolean {
  return typeof window !== "undefined" && Boolean(window.electronAPI);
}

/** What went wrong in the desktop app. Electron puts the name of the call in front of it. */
export function desktopErrorWords(error: unknown): string {
  const text = error instanceof Error ? error.message : "That did not work.";
  return text.replace(/^Error invoking remote method '[^']*': (?:\w*Error: )?/, "");
}

// ── 7A: Window controls ─────────────────────────────────────────────────────

export function electronMinimize(): void {
  window.electronAPI?.minimizeWindow();
}

export function electronMaximize(): void {
  window.electronAPI?.maximizeWindow();
}

export function electronClose(): void {
  window.electronAPI?.closeWindow();
}

// ── 7B: System tray ─────────────────────────────────────────────────────────

/**
 * Push the current mission status to the system tray icon.
 * No-op in the browser.
 */
export function electronUpdateTray(payload: {
  activeMissions: number;
  status: "live" | "offline";
}): void {
  if (!isElectron()) return;
  window.electronAPI?.updateTray(payload);
}

// ── 7C: File system ─────────────────────────────────────────────────────────

/**
 * Open Electron's native directory/file picker. Returns selected paths,
 * or `null` when cancelled or running outside Electron.
 */
export async function electronShowOpenDialog(options: {
  title?: string;
  properties?: ("openFile" | "openDirectory" | "multiSelections")[];
  filters?: Array<{ name: string; extensions: string[] }>;
} = {}): Promise<string[] | null> {
  if (!isElectron() || !window.electronAPI) return null;
  return window.electronAPI.showOpenDialog(options);
}

/**
 * Open Electron's native save-file dialog. Returns the chosen path,
 * or `null` when cancelled or running outside Electron.
 */
export async function electronShowSaveDialog(options: {
  title?: string;
  defaultPath?: string;
  filters?: Array<{ name: string; extensions: string[] }>;
} = {}): Promise<string | null> {
  if (!isElectron() || !window.electronAPI) return null;
  return window.electronAPI.showSaveDialog(options);
}

// ── 7D: App version ─────────────────────────────────────────────────────────

/** Returns the running app version (e.g. "0.1.0") or null in the browser. */
export async function electronGetAppVersion(): Promise<string | null> {
  if (!isElectron() || !window.electronAPI) return null;
  return window.electronAPI.getAppVersion();
}

/** Ask about updates, or act on one. Null in the browser, which is updated with the services. */
export async function electronUpdate(action: UpdateAction): Promise<UpdateStatus | null> {
  if (!isElectron() || !window.electronAPI) return null;
  return window.electronAPI.update(action);
}

// ── 7F: Shell — open artifact directory ─────────────────────────────────────

/**
 * Opens the artifact output directory (or the parent folder of a file path)
 * in the system file manager (Finder / Explorer / Nautilus).
 *
 * Only functional in the Electron desktop shell. No-op in the browser.
 * Used by the Output page's "Open in Folder" button (rendered only when
 * isElectron() is true).
 */
export async function shellOpenArtifactDir(dirPath: string): Promise<void> {
  if (!isElectron() || !window.electronAPI) return;
  return window.electronAPI.openArtifactDir(dirPath);
}

// ── Videos ──────────────────────────────────────────────────────────────────

/** Save a video with the desktop's own save window. Null in the browser, which downloads instead. */
export async function electronSaveVideo(request: VideoFileRequest): Promise<VideoFileResult | null> {
  if (!isElectron() || !window.electronAPI) return null;
  return window.electronAPI.saveVideo(request);
}

/** Open a video in the app the PC uses for videos. Null in the browser, which cannot. */
export async function electronOpenVideo(request: VideoFileRequest): Promise<VideoFileResult | null> {
  if (!isElectron() || !window.electronAPI) return null;
  return window.electronAPI.openVideo(request);
}

// ── The second copy of the backups ──────────────────────────────────────────

/** Ask about, or change, the second copy of the backups. Null in the browser, which has none. */
export async function electronSecondCopy(action: SecondCopyAction): Promise<BackupMirrorStatus | null> {
  if (!isElectron() || !window.electronAPI) return null;
  return window.electronAPI.secondCopy(action);
}

// ── Health ──────────────────────────────────────────────────────────────────

/** What Docker and the PC's drive say right now. Null in the browser, which can't look. */
export async function electronPcHealth(): Promise<PcHealth | null> {
  // An installed desktop app older than the console doesn't have it yet.
  return (await window.electronAPI?.pcHealth?.()) ?? null;
}

// ── A9: The support file ─────────────────────────────────────────────────────

/** Makes the support file on this PC, also with the backend down. Null in the browser. */
export async function electronMakeSupportFile(): Promise<SupportFileResult | null> {
  if (!isElectron() || !window.electronAPI) return null;
  return window.electronAPI.makeSupportFile();
}

/** Whether Windows notifications are shown; with a value, sets it first. Null in the browser. */
export async function electronNotificationsEnabled(enabled?: boolean): Promise<boolean | null> {
  if (!isElectron() || !window.electronAPI) return null;
  return window.electronAPI.notificationsEnabled(enabled);
}

/** Save a production as one zip file with the desktop's save window. Null in the browser. */
export async function electronSaveExport(request: ExportRequest): Promise<VideoFileResult | null> {
  if (!isElectron() || !window.electronAPI) return null;
  return window.electronAPI.saveExport(request);
}

/**
 * 7E — Electron preload script.
 *
 * Runs in the renderer process before page load but has access to Node.js APIs.
 * contextBridge.exposeInMainWorld is the ONLY safe way to share functionality
 * with the renderer when contextIsolation:true (which is mandatory for security).
 *
 * The shape exposed here MUST match the `Window["electronAPI"]` declaration in
 * `app/lib/electron-bridge.ts`. Any mismatch causes silent TypeScript errors in
 * the renderer.
 *
 * Build: tsc --project electron/tsconfig.json → dist/electron/preload.js
 * Referenced as: webPreferences.preload = path.join(__dirname, "preload.js")
 */

import { contextBridge, ipcRenderer } from "electron";
import {
  IPC_CHANNELS,
  type BackupMirrorStatus,
  type PcHealth,
  type SecondCopyAction,
  type SupportFileResult,
  type ExportRequest,
  type UpdateAction,
  type UpdateStatus,
  type VideoFileRequest,
  type VideoFileResult,
} from "../app/lib/electron-bridge";

contextBridge.exposeInMainWorld("electronAPI", {

  // ── 7A: Window controls ────────────────────────────────────────────────
  minimizeWindow: () =>
    ipcRenderer.send(IPC_CHANNELS.WINDOW_MINIMIZE),

  maximizeWindow: () =>
    ipcRenderer.send(IPC_CHANNELS.WINDOW_MAXIMIZE),

  closeWindow: () =>
    ipcRenderer.send(IPC_CHANNELS.WINDOW_CLOSE),

  isMaximized: (): Promise<boolean> =>
    ipcRenderer.invoke(IPC_CHANNELS.WINDOW_IS_MAXIMIZED),

  onWindowStateChange: (cb: (maximized: boolean) => void): (() => void) => {
    const handler = (_: unknown, maximized: boolean) => cb(maximized);
    ipcRenderer.on(IPC_CHANNELS.WINDOW_STATE_CHANGED, handler);
    return () => ipcRenderer.removeListener(IPC_CHANNELS.WINDOW_STATE_CHANGED, handler);
  },

  // ── 7B: System tray ───────────────────────────────────────────────────
  updateTray: (payload: { activeMissions: number; status: "live" | "offline" }) =>
    ipcRenderer.send(IPC_CHANNELS.TRAY_UPDATE, payload),

  // ── 7C: File system dialogs ───────────────────────────────────────────
  showOpenDialog: (options: object): Promise<string[] | null> =>
    ipcRenderer.invoke(IPC_CHANNELS.FS_SHOW_OPEN, options),

  showSaveDialog: (options: object): Promise<string | null> =>
    ipcRenderer.invoke(IPC_CHANNELS.FS_SHOW_SAVE, options),

  // ── 7D: App version and updates ─────────────────────────────────────────
  getAppVersion: (): Promise<string> =>
    ipcRenderer.invoke(IPC_CHANNELS.UPDATER_GET_VERSION),

  update: (action: UpdateAction): Promise<UpdateStatus> =>
    ipcRenderer.invoke(IPC_CHANNELS.UPDATER_ACT, action),

  // ── 7F: Shell — open artifact directory ─────────────────────────────────
  openArtifactDir: (dirPath: string): Promise<void> =>
    ipcRenderer.invoke(IPC_CHANNELS.SHELL_OPEN_ARTIFACT_DIR, dirPath),

  // ── Videos ────────────────────────────────────────────────────────────
  saveVideo: (request: VideoFileRequest): Promise<VideoFileResult> =>
    ipcRenderer.invoke(IPC_CHANNELS.VIDEO_SAVE, request),

  openVideo: (request: VideoFileRequest): Promise<VideoFileResult> =>
    ipcRenderer.invoke(IPC_CHANNELS.VIDEO_OPEN, request),

  saveExport: (request: ExportRequest): Promise<VideoFileResult> =>
    ipcRenderer.invoke(IPC_CHANNELS.EXPORT_SAVE, request),

  // ── The second copy of the backups ────────────────────────────────────
  secondCopy: (action: SecondCopyAction): Promise<BackupMirrorStatus> =>
    ipcRenderer.invoke(IPC_CHANNELS.BACKUP_SECOND_COPY, action),

  // ── Health ────────────────────────────────────────────────────────────
  pcHealth: (): Promise<PcHealth> =>
    ipcRenderer.invoke(IPC_CHANNELS.HEALTH_PC),

  // ── Misc ──────────────────────────────────────────────────────────────
  getPlatform: (): Promise<"darwin" | "win32" | "linux"> =>
    ipcRenderer.invoke(IPC_CHANNELS.APP_PLATFORM),

  // ── A9: The support file ────────────────────────────────────────────────
  makeSupportFile: (): Promise<SupportFileResult> =>
    ipcRenderer.invoke(IPC_CHANNELS.DIAGNOSTICS_GENERATE),

  // ── Windows notifications ─────────────────────────────────────────────
  notificationsEnabled: (enabled?: boolean): Promise<boolean> =>
    ipcRenderer.invoke(IPC_CHANNELS.NOTIFICATIONS, enabled),

  onNavigate: (cb: (route: string) => void): (() => void) => {
    const handler = (_: unknown, route: string) => cb(route);
    ipcRenderer.on(IPC_CHANNELS.NAVIGATE, handler);
    return () => ipcRenderer.removeListener(IPC_CHANNELS.NAVIGATE, handler);
  },
});

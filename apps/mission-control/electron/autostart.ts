/** "Start with Windows": chosen by the person, off by default. */
import { app } from "electron";

import { desktop } from "./desktop-state";
import { AUTOSTART_NAME } from "./identity";
import { logLine } from "./logs";

function loginItemQuery() {
  return { path: process.execPath, args: ["--hidden"], name: AUTOSTART_NAME };
}

export function isAutoStartEnabled(): boolean {
  if (process.platform !== "win32" || !app.isPackaged) return false;
  return app.getLoginItemSettings(loginItemQuery()).openAtLogin;
}

export function setAutoStart(enabled: boolean): void {
  if (process.platform !== "win32" || !app.isPackaged) return;
  app.setLoginItemSettings({ ...loginItemQuery(), openAtLogin: enabled });
  logLine(`start with Windows ${enabled ? "enabled" : "disabled"}`);
  desktop.tray?.refresh();
}

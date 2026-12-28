/** The app's own logs, with every known secret masked. */
import fs from "fs";
import path from "path";
import { app, shell } from "electron";

import { RotatingLog, tidyLogs } from "./app-log";
import { installCrashHandlers } from "./diagnostics";
import "./identity";
import { Masker } from "./redact";

const LOGS_DIR = path.join(app.getPath("userData"), "Logs");
export const masker = new Masker();
const mask = (text: string) => masker.mask(text);
export const appLog = new RotatingLog({ dir: LOGS_DIR, name: "factory", mask });
/** What the console's own server prints. A busy one must not push the app's lines out. */
export const consoleLog = new RotatingLog({ dir: LOGS_DIR, name: "console-server", mask });

export function logLine(line: string): void {
  console.log(appLog.write(line));
}

export function openLogs(): void {
  fs.mkdirSync(LOGS_DIR, { recursive: true });
  void shell.openPath(LOGS_DIR);
}

/** Only the instance that stays may move or shorten the logs. */
export const tidyOwnLogs = (): void => tidyLogs(LOGS_DIR, mask);

// A8 — install application-boundary crash handlers before anything else can throw.
installCrashHandlers({ mask, log: logLine });

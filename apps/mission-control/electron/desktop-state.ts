/** What the parts of the desktop app share while it runs. */
import { app, type BrowserWindow } from "electron";

import type { TrayController } from "./tray";

export const desktop = {
  /** The console's window. */
  window: null as BrowserWindow | null,
  /** Where the console is served; videos are fetched through its gateway proxy. */
  consoleUrl: "",
  tray: null as TrayController | null,
  isQuitting: false,
  /** Until the first start is over, the console has no backend settings to run with. */
  startingUp: true,
  /** The person stopped the studio in the tray: that is no trouble to tell them about. */
  stoppedOnPurpose: false,
};

/** Ends the app for good: without this, closing the window only hides it. */
export function quit(): void {
  desktop.isQuitting = true;
  app.quit();
}

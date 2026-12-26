/** Windows notifications. */
import path from "path";
import { app, Notification } from "electron";

import { desktop } from "./desktop-state";
import { readHealth } from "./gateway";
import type { HealthItem } from "./health-source";
import { logLine } from "./logs";
import { showMainWindow } from "./main-window";
import { Notifier } from "./notifier";
import { readServiceStates } from "./service-health";
import { tlsRenewal } from "./services";

/** Troubles that only the desktop app knows of. */
function ownTroubles(): HealthItem[] {
  const detail = tlsRenewal.problem();
  if (!detail) return [];
  return [{ id: "certificate", area: "desktop", state: "critical", title: "The studio will soon stop working", detail, fix: null, since: null }];
}

/** Windows forgets the click on a notification whose object is gone. */
const shownNotices = new Set<Notification>();

export function notify({ title, body, route }: { title: string; body: string; route?: string }): void {
  if (!Notification.isSupported()) return;
  const notice = new Notification({ title, body });
  shownNotices.add(notice);
  notice.on("click", () => {
    shownNotices.delete(notice);
    showMainWindow(route);
  });
  // It stays in the notification center after it closes, and can be clicked there.
  if (shownNotices.size > 20) shownNotices.delete(shownNotices.values().next().value!);
  notice.show();
}

export const notifier = new Notifier({
  stateFile: path.join(app.getPath("userData"), "notifications.json"),
  source: { services: readServiceStates, health: readHealth },
  show: notify,
  quiet: () => desktop.startingUp || desktop.isQuitting || desktop.stoppedOnPurpose || desktop.tray === null || desktop.tray.isBusy(),
  own: ownTroubles,
  log: logLine,
});

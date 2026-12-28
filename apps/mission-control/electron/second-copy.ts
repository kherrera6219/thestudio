/** The second copy of the backups (backup-mirror.ts), with its windows and its reminder. */
import path from "path";
import { app, dialog } from "electron";

import type { SecondCopyAction } from "../app/lib/electron-bridge";
import { BackupMirror } from "./backup-mirror";
import { desktop } from "./desktop-state";
import { logLine } from "./logs";
import { notifier, notify } from "./notices";

/** A missing second copy is brought up once a week, not every day. */
const REMIND_MS = 7 * 24 * 60 * 60_000;

export class SecondCopy {
  private remindedAt = 0;
  private readonly mirror = new BackupMirror({
    stateFile: path.join(app.getPath("userData"), "second-copy.json"),
    source: path.join(app.getPath("userData"), "output", "backups"),
    log: logLine,
  });

  private readonly actions: Record<SecondCopyAction, () => Promise<unknown>> = {
    status: async () => undefined,
    choose: () => this.choose(),
    // These can take hours, so the answer is that they have begun.
    copy: async () => void this.mirror.copyNow(),
    bring_back: async () => void this.mirror.bringBack(),
    forget: () => this.mirror.forget(),
    decline: () => this.mirror.decline(),
  };

  /** Does what the page asks, and answers how things are after it. */
  async act(action: unknown) {
    if (typeof action !== "string" || !Object.hasOwn(this.actions, action)) throw new Error("unknown request");
    await this.actions[action as SecondCopyAction]();
    return this.mirror.status();
  }

  private async choose(): Promise<void> {
    const options: Electron.OpenDialogOptions = {
      title: "Choose a folder for the second copy of your backups",
      buttonLabel: "Use this folder",
      properties: ["openDirectory", "createDirectory"],
    };
    const choice = desktop.window
      ? await dialog.showOpenDialog(desktop.window, options)
      : await dialog.showOpenDialog(options);
    if (!choice.canceled && choice.filePaths[0]) await this.mirror.choose(choice.filePaths[0]);
  }

  async lookAfter(): Promise<void> {
    await this.mirror.tick();
    const { folder, overdueDays } = await this.mirror.status();
    if (!folder || !overdueDays || Date.now() - this.remindedAt < REMIND_MS || !notifier.enabled) return;
    this.remindedAt = Date.now();
    notify({
      title: "Your backups have no recent second copy",
      body: `There has been none for ${overdueDays} days. Plug in the drive, or look in Settings, Backups.`,
      route: "/settings#backups",
    });
  }
}

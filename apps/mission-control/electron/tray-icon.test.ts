// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from "vitest";

const { trays, icons, menus, FakeTray } = vi.hoisted(() => {
  const trays: InstanceType<typeof FakeTray>[] = [];
  class FakeTray {
    toolTip = "";
    destroyed = false;
    listeners: Record<string, () => void> = {};
    constructor(public icon: { path: string }) {
      trays.push(this);
    }
    setToolTip(text: string) { this.toolTip = text; }
    setContextMenu() { /* the menu is read from buildFromTemplate */ }
    on(name: string, listener: () => void) { this.listeners[name] = listener; }
    destroy() { this.destroyed = true; }
  }
  return { trays, FakeTray, icons: new Set<string>(), menus: [] as { label?: string; click?: () => void }[][] };
});

vi.mock("electron", () => ({
  app: { getAppPath: () => "/app" },
  Menu: { buildFromTemplate: (template: (typeof menus)[number]) => menus.push(template) },
  nativeImage: {
    createFromPath: (path: string) => ({ path, isEmpty: () => !icons.has(path.replaceAll("\\", "/")) }),
    createEmpty: () => ({ path: "" }),
  },
  Tray: FakeTray,
}));

import { setupTray, type TrayActions } from "./tray";

const showWindow = vi.fn();
const start = () => setupTray({ showWindow, isAutoStartEnabled: () => false } as unknown as TrayActions);
const firstLine = () => menus.at(-1)?.[0].label;

beforeEach(() => {
  trays.length = menus.length = 0;
  icons.clear();
});

describe("the tray icon", () => {
  it("shows the studio's state in its tip and its menu", () => {
    const tray = start();
    expect(trays[0].toolTip).toBe("theStudio Console — Studio starting…");
    tray.setHealth("running");
    expect(trays[0].toolTip).toBe("theStudio Console — Studio running");
    expect(firstLine()).toBe("Studio running");
    tray.setBusy("Stopping studio…");
    expect(firstLine()).toBe("Stopping studio…");
    tray.setBusy(null);
    expect(firstLine()).toBe("Studio running");
    tray.destroy();
    expect(trays[0].destroyed).toBe(true);
  });

  it("does not rebuild an open menu when nothing changed", () => {
    const tray = start();
    tray.setHealth("running");
    const built = menus.length;
    tray.setHealth("running");
    expect(menus).toHaveLength(built);
  });

  it("opens the console on a click", () => {
    start();
    trays[0].listeners.click();
    trays[0].listeners["double-click"]();
    expect(showWindow).toHaveBeenCalledTimes(2);
  });

  it("finds its picture in the installed app, and works without one", () => {
    start();
    expect(trays[0].icon.path).toBe("");
    const file = process.platform === "win32" ? "tray-icon-win.ico" : "tray-icon.png";
    icons.add(`/app/.next/standalone/public/${file}`);
    start();
    expect(trays[1].icon.path.replaceAll("\\", "/")).toBe(`/app/.next/standalone/public/${file}`);
  });
});

// @vitest-environment node
import fs from "fs";
import os from "os";
import path from "path";

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { healthAnswer, type HealthItem, type HealthState, type ServiceState, type ServiceStates } from "./health-source";
import { HEALTH_PAGE, Notifier, type Notice } from "./notifier";

const MINUTE = 60_000;
const item = (id: string, state: HealthState, title = id): HealthItem => ({
  id, area: "x", state, title, detail: "What happened.", fix: "What to do.", since: null,
});

let folder = "";
beforeEach(() => { folder = fs.mkdtempSync(path.join(os.tmpdir(), "notifier-")); });
afterEach(() => fs.rmSync(folder, { recursive: true, force: true }));

/** A studio whose troubles the test sets, and an app that looks once a minute. */
function studio() {
  const world = {
    clock: Date.parse("2026-12-26T10:00:00Z"),
    docker: "running" as ServiceStates["docker"],
    redis: "running" as ServiceState,
    /** null: the backend does not answer. */
    items: [] as HealthItem[] | null,
    askable: true,
    quiet: false,
    own: [] as HealthItem[],
    shown: [] as Notice[],
  };
  const app = () => new Notifier({
    stateFile: path.join(folder, "notifications.json"),
    source: {
      services: async () => {
        if (!world.askable) throw new Error("no docker");
        return { docker: world.docker, services: [
          { service: "redis", label: "The queue", state: world.redis, detail: null },
          { service: "postgres", label: "The database", state: "running", detail: null },
        ] };
      },
      health: async () => (world.items ? { checked_at: "", items: world.items } : null),
    },
    show: (notice) => world.shown.push(notice),
    quiet: () => world.quiet,
    own: () => world.own,
    now: () => world.clock,
  });
  let notifier = app();
  const minutes = async (count: number) => {
    for (let i = 0; i < count; i += 1) {
      world.clock += MINUTE;
      await notifier.tick();
    }
  };
  const titles = () => world.shown.splice(0).map(({ title }) => title);
  return { world, minutes, titles, restart: () => { notifier = app(); }, notifier: () => notifier };
}

describe("Windows notifications", () => {
  it.each([
    ["disk", HEALTH_PAGE],
    ["job:j-1", HEALTH_PAGE],
    ["backup", "/settings#backups"],
    ["spend:prod 1", "/productions/detail?id=prod%201"],
    ["service:api-gateway", HEALTH_PAGE],
  ])("tells %s once, opens the right page, and tells it again when it comes back", async (id, route) => {
    const { world, minutes, titles } = studio();
    // Docker does not say anything about the gateway here.
    world.askable = false;
    await minutes(5);
    expect(world.shown).toEqual([]);
    world.items = [item(id, "warning", "Trouble")];
    await minutes(5);
    expect(world.shown).toEqual([{ title: "Trouble", body: "What happened. What to do.", route }]);
    world.items = [item(id, "critical", "Trouble")];
    await minutes(5);
    expect(titles()).toEqual(["Trouble"]);

    world.items = [item(id, "ok")];
    await minutes(3);
    world.items = [item(id, "warning", "Again")];
    await minutes(5);
    expect(titles()).toEqual(["Again"]);
  });

  it("tells a stopped service, but not one that is starting or was away for a moment", async () => {
    const { world, minutes, titles } = studio();
    await minutes(3);
    world.redis = "starting";
    await minutes(10);
    world.redis = "stopped";
    await minutes(2);
    world.redis = "running";
    await minutes(1);
    world.redis = "stopped";
    await minutes(2);
    expect(titles()).toEqual([]);
    await minutes(10);
    expect(titles()).toEqual(["The queue has stopped"]);
    // On its way back, it is not over yet.
    world.redis = "starting";
    await minutes(5);
    world.redis = "unhealthy";
    await minutes(5);
    expect(titles()).toEqual([]);
    world.redis = "running";
    await minutes(2);
    world.redis = "unhealthy";
    await minutes(5);
    expect(titles()).toEqual(["The queue does not work properly"]);
  });

  it("says one thing when Docker stops, not one for each service", async () => {
    const { world, minutes, titles } = studio();
    await minutes(3);
    Object.assign(world, { docker: "stopped", redis: "stopped", items: null });
    await minutes(10);
    expect(titles()).toEqual(["The studio has stopped"]);
    Object.assign(world, { docker: "running", redis: "running" });
    await minutes(3);
    world.docker = "missing";
    await minutes(5);
    expect(world.shown[0].body).toContain("not installed");
  });

  it("does not repeat anything after a restart, and notices there what is over", async () => {
    const { world, minutes, titles, restart } = studio();
    world.items = [item("disk", "warning")];
    await minutes(5);
    expect(titles()).toEqual(["disk"]);
    restart();
    await minutes(10);
    expect(titles()).toEqual([]);
    world.items = [item("disk", "ok")];
    restart();
    await minutes(5);
    world.items = [item("disk", "warning")];
    restart();
    await minutes(5);
    expect(titles()).toEqual(["disk"]);
  });

  it("keeps still while the studio starts, stops or updates, and for a while after", async () => {
    const { world, minutes, titles } = studio();
    world.quiet = true;
    Object.assign(world, { redis: "stopped", items: [item("disk", "critical")] });
    await minutes(30);
    world.quiet = false;
    await minutes(1);
    expect(titles()).toEqual([]);
    world.redis = "running";
    await minutes(5);
    expect(titles()).toEqual(["disk"]);
  });

  it("keeps still when the person stops the studio while it is looking", async () => {
    const { world, minutes, titles, notifier } = studio();
    await minutes(3);
    world.items = [item("disk", "critical")];
    world.clock += MINUTE;
    const look = notifier().tick();
    world.quiet = true;
    await look;
    expect(titles()).toEqual([]);
  });

  it("waits again after the PC slept, when everything starts anew", async () => {
    const { world, minutes, titles } = studio();
    await minutes(3);
    world.redis = "stopped";
    await minutes(2);
    world.clock += 8 * 60 * MINUTE;
    await minutes(1);
    expect(titles()).toEqual([]);
    world.redis = "running";
    await minutes(5);
    expect(titles()).toEqual([]);
  });

  it("does not take silence for the end of trouble", async () => {
    const { world, minutes, titles } = studio();
    world.items = [item("disk", "warning"), item("job:1", "critical")];
    await minutes(5);
    expect(titles()).toEqual(["disk", "job:1"]);
    for (const silent of [null, [item("disk", "unknown"), item("job:1", "unknown")]]) {
      world.items = silent;
      await minutes(5);
      world.items = [item("disk", "warning"), item("job:1", "critical")];
      await minutes(5);
    }
    expect(titles()).toEqual([]);
    // A job that is gone from the list is over; the disk is always on it.
    world.items = [];
    await minutes(5);
    world.items = [item("disk", "warning"), item("job:1", "critical")];
    await minutes(5);
    expect(titles()).toEqual(["job:1"]);
  });

  it("leaves out what it was not made for, and makes one of many", async () => {
    const { world, minutes } = studio();
    world.items = [item("errors", "critical"), item("restore_test", "warning"), ...["1", "2", "3", "4"].map((n) => item(`job:${n}`, "critical", `Job ${n}`))];
    await minutes(5);
    expect(world.shown).toEqual([
      { title: "4 things in the studio need a look", body: "Job 1. Job 2. Job 3.", route: HEALTH_PAGE },
    ]);
  });

  it("can be switched off and on, also over a restart", async () => {
    const { world, minutes, titles, restart, notifier } = studio();
    expect(notifier().enabled).toBe(true);
    notifier().setEnabled(false);
    world.items = [item("disk", "warning")];
    await minutes(5);
    restart();
    await minutes(5);
    expect(notifier().enabled).toBe(false);
    expect(titles()).toEqual([]);
    notifier().setEnabled(true);
    await minutes(1);
    expect(titles()).toEqual(["disk"]);
  });

  it("tells of certificates that can't be renewed, and of a full disk that holds no file", async () => {
    const { world, minutes, titles } = studio();
    fs.mkdirSync(path.join(folder, "notifications.json"));
    world.own = [item("certificate", "critical")];
    await minutes(10);
    expect(titles()).toEqual(["certificate"]);
    world.own = [];
    await minutes(3);
    world.own = [item("certificate", "critical")];
    await minutes(5);
    expect(titles()).toEqual(["certificate"]);
  });
});

describe("what the backend answers", () => {
  it("is used only in the agreed form", async () => {
    expect(healthAnswer(null)).toBeNull();
    expect(healthAnswer({ detail: "no" })).toBeNull();
    const good = item("disk", "ok");
    expect(healthAnswer({ items: [good, null, { ...good, state: "fine" }, { ...good, id: 5 }] })).toEqual({ checked_at: "", items: [good] });
  });
});

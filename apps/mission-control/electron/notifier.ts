/**
 * Tells the person about trouble with a Windows notification: a service that stopped, a full
 * disk, a failed job, an old backup, a spending cap that is nearly used.
 *
 * Each trouble is told once. It is forgotten when it is over, so it is told again if it comes
 * back. What was told is kept in a file, so a restart does not repeat it.
 */
import fs from "fs";

import type { HealthItem, HealthSource, ServiceStates } from "./health-source";

/** Where the Health page is, and the page behind each kind of trouble. */
export const HEALTH_PAGE = "/health";

export type Notice = { title: string; body: string; route: string };
export type NotifierOptions = {
  stateFile: string;
  source: HealthSource;
  show: (notice: Notice) => void;
  /** The app is starting, stopping or updating the studio, or the person has stopped it. */
  quiet: () => boolean;
  /** Troubles the app itself knows of. */
  own?: () => HealthItem[];
  now?: () => number;
  log?: (line: string) => void;
};

/** Containers come up one after the other, also after the PC slept. */
const SETTLE_MS = 2 * 60_000;
/** The looks come every minute; with a gap like this between two, the PC slept. */
const SLEPT_MS = 5 * 60_000;
/** Looks in a row (one a minute) before a service counts as stopped, and before trouble counts as over. */
const LOOKS_TO_TELL: Record<string, number> = { service: 3, docker: 3 };
const LOOKS_TO_FORGET = 2;
/** More than this at once become one notification. */
const AT_ONCE = 3;

type Trouble = Notice & { key: string };
/** null: nothing is known about it right now, so nothing changes. */
type Findings = { bad: Trouble[]; good: Set<string>; gone: (key: string) => boolean };
type Saved = { enabled: boolean; told: Record<string, string> };

function routeOf(id: string): string {
  const [kind, name] = [id.split(":", 1)[0], id.slice(id.indexOf(":") + 1)];
  if (kind === "spend" && id.includes(":")) return `/productions/detail?id=${encodeURIComponent(name)}`;
  if (kind === "backup") return "/settings#backups";
  return HEALTH_PAGE;
}

const TOLD_KINDS = ["service", "disk", "job", "backup", "spend", "certificate"];

function fromHealth(items: HealthItem[]): Trouble[] {
  return items
    .filter(({ id, state }) => TOLD_KINDS.includes(id.split(":", 1)[0]) && (state === "warning" || state === "critical"))
    .map(({ id, title, detail, fix }) => ({
      key: id, title, body: [detail, fix].filter(Boolean).join(" "), route: routeOf(id),
    }));
}

function fromServices({ docker, services }: ServiceStates): Findings {
  if (docker !== "running") {
    return {
      bad: [{
        key: "docker",
        title: "The studio has stopped",
        body: docker === "missing" ? "Docker Desktop is not installed any more." : "Docker Desktop is not running. Start it, then choose Start studio in the tray menu.",
        route: HEALTH_PAGE,
      }],
      good: new Set(),
      gone: () => false,
    };
  }
  const down = services.filter(({ state }) => ["stopped", "missing", "unhealthy"].includes(state));
  return {
    bad: down.map(({ service, label, state }) => ({
      key: `service:${service}`,
      title: state === "unhealthy" ? `${label} does not work properly` : `${label} has stopped`,
      body: "Choose Start studio in the tray menu to start it again.",
      route: HEALTH_PAGE,
    })),
    good: new Set(["docker", ...services.filter(({ state }) => state === "running").map(({ service }) => `service:${service}`)]),
    gone: () => false,
  };
}

export class Notifier {
  private saved: Saved;
  private readonly now: () => number;
  private quietUntil: number;
  private lastTick: number;
  /** Looks in a row at which a trouble was there (above 0) or was over (below 0). */
  private readonly looks = new Map<string, number>();
  private looking = false;

  constructor(private readonly options: NotifierOptions) {
    this.now = options.now ?? Date.now;
    this.quietUntil = this.now() + SETTLE_MS;
    this.lastTick = this.now();
    this.saved = this.read();
  }

  get enabled(): boolean {
    return this.saved.enabled;
  }

  setEnabled(enabled: boolean): void {
    this.saved.enabled = enabled;
    this.write();
  }

  /** One look, once a minute. */
  async tick(): Promise<void> {
    if (this.now() - this.lastTick > SLEPT_MS) this.settle();
    this.lastTick = this.now();
    if (this.looking || !this.mayTell()) return;
    this.looking = true;
    try {
      const { source, own } = this.options;
      const [services, health] = await Promise.all([source.services().catch(() => null), source.health().catch(() => null)]);
      // The person may have stopped the studio while the answers were on their way.
      if (!this.mayTell()) return;
      const found: Findings[] = [];
      if (services) found.push(fromServices(services));
      if (health) {
        const listed = new Map(health.items.map((item) => [item.id, item.state]));
        // Docker knows better which containers run; without it, the backend's word counts.
        const asked = services ? health.items.filter(({ id }) => !id.startsWith("service:")) : health.items;
        found.push({
          bad: fromHealth(asked),
          good: new Set(asked.filter(({ state }) => state === "ok").map(({ id }) => id)),
          // A job that was run again, or a film that is finished, is not in the list any more.
          gone: (key) => /^(job|spend):/.test(key) && !listed.has(key),
        });
      }
      if (own) {
        const items = own();
        found.push({ bad: fromHealth(items), good: new Set(), gone: (key) => key === "certificate" && items.length === 0 });
      }
      this.weigh(found);
    } finally {
      this.looking = false;
    }
  }

  private mayTell(): boolean {
    if (this.options.quiet()) this.settle();
    return this.saved.enabled && this.now() >= this.quietUntil;
  }

  private settle(): void {
    this.quietUntil = this.now() + SETTLE_MS;
    this.looks.clear();
  }

  private weigh(found: Findings[]): void {
    const { told } = this.saved;
    const bad = new Map(found.flatMap((one) => one.bad).map((trouble) => [trouble.key, trouble]));
    const over = Object.keys(told).filter((key) => !bad.has(key) && found.some(({ good, gone }) => good.has(key) || gone(key)));
    let changed = false;
    for (const key of over) {
      const looks = Math.min(0, this.looks.get(key) ?? 0) - 1;
      this.looks.set(key, looks);
      if (looks > -LOOKS_TO_FORGET) continue;
      delete told[key];
      this.looks.delete(key);
      changed = true;
    }
    const fresh: Trouble[] = [];
    for (const trouble of bad.values()) {
      const { key } = trouble;
      const looks = Math.max(0, this.looks.get(key) ?? 0) + 1;
      this.looks.set(key, looks);
      if (key in told || looks < (LOOKS_TO_TELL[key.split(":", 1)[0]] ?? 1)) continue;
      fresh.push(trouble);
      told[key] = new Date(this.now()).toISOString();
      changed = true;
    }
    // Trouble that came and went before it was told starts to count anew.
    for (const [key, looks] of this.looks) if (looks > 0 && !bad.has(key)) this.looks.delete(key);
    // Saved first: a crash may lose a notification, but never repeats one.
    if (changed) this.write();
    this.show(fresh);
  }

  private show(fresh: Trouble[]): void {
    if (fresh.length > AT_ONCE) {
      const names = fresh.slice(0, AT_ONCE).map(({ title }) => title).join(". ");
      this.options.show({ title: `${fresh.length} things in the studio need a look`, body: `${names}.`, route: HEALTH_PAGE });
      return;
    }
    for (const { title, body, route } of fresh) this.options.show({ title, body, route });
  }

  private read(): Saved {
    try {
      const saved = JSON.parse(fs.readFileSync(this.options.stateFile, "utf-8")) as Partial<Saved>;
      const told = typeof saved.told === "object" && saved.told !== null ? saved.told : {};
      return { enabled: saved.enabled !== false, told: { ...told } };
    } catch {
      return { enabled: true, told: {} };
    }
  }

  private write(): void {
    const partial = `${this.options.stateFile}.partial`;
    try {
      fs.writeFileSync(partial, JSON.stringify(this.saved), { flush: true });
      fs.renameSync(partial, this.options.stateFile);
    } catch (error) {
      // A full disk is trouble too: it is told all the same.
      this.options.log?.(`could not save which notifications were shown: ${String(error)}`);
    }
  }
}

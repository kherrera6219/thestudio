/**
 * What the Health page shows, put together from the two sides that can look: the studio's own
 * answer, and Docker on this PC, which the desktop app also asks while the studio is down.
 */
import { ApiError, errorWords, type HealthItem } from "./api-client";
import type { PcHealth, ServiceState } from "./electron-bridge";
import { formatFileSize } from "./format";

export type { HealthItem };

export const AREAS: Array<{ area: HealthItem["area"]; title: string }> = [
  { area: "services", title: "Services" },
  { area: "disk", title: "Disk space" },
  { area: "backups", title: "Backups" },
  { area: "jobs", title: "Work" },
  { area: "spending", title: "Spending" },
  { area: "errors", title: "Errors" },
];

/** The studio's last answer. `away`: it gave none, and why. */
export type StudioAnswer = { items: HealthItem[] } | { away: true; words: string; refused: boolean };

const START = "Choose Start studio in the menu of theStudio's icon next to the clock.";
// Films go on without these.
const SIDE_SERVICES = new Set(["jaeger", "dashboard"]);
// The same limits as in studio_health.py.
const DISK_LOW = 20e9;
const DISK_FULL = 5e9;

const item = (
  id: string,
  area: HealthItem["area"],
  state: HealthItem["state"],
  title: string,
  detail: string,
  fix: string | null = null,
): HealthItem => ({ id, area, state, title, detail, fix, since: null });

/** Whether a failed request means that the studio is not there, and not that it said no. */
export function studioAway(error: unknown): StudioAnswer {
  const status = error instanceof ApiError ? error.statusCode : 0;
  const refused = status !== 0 && status !== 408 && status !== 404 && status < 500;
  return { away: true, refused, words: errorWords(error, "It did not answer.") };
}

function ofDocker({ service, label, state, detail }: ServiceState): HealthItem {
  const id = `service:${service}`;
  if (state === "running") return item(id, "services", "ok", `${label} is running`, "Docker says so.");
  if (state === "starting") {
    return item(id, "services", "warning", `${label} is starting`, detail ?? "", "Wait a minute. This page looks again by itself.");
  }
  const how = SIDE_SERVICES.has(service) ? "warning" : "critical";
  if (state === "unhealthy") {
    const fix = "Choose Stop studio and then Start studio in the menu of theStudio's icon next to the clock. If this stays, restart Docker Desktop.";
    return item(id, "services", how, `${label} is not well`, detail ?? "", fix);
  }
  const title = state === "stopped" ? `${label} has stopped` : `${label} is not there`;
  return item(id, "services", how, title, detail ?? (state === "stopped" ? "It is switched off." : "It was never started, or was removed."), START);
}

function services(pc: PcHealth): HealthItem[] {
  if (pc.docker === "running") return pc.services.map(ofDocker);
  const [title, fix] =
    pc.docker === "missing"
      ? ["Docker Desktop is not installed", "Install Docker Desktop from docker.com, start it, and open theStudio again."]
      : ["Docker Desktop is not running", `Start Docker Desktop and wait until it says that it is running. ${START}`];
  return [
    item("docker", "services", "critical", title, "Every part of the studio runs in it, so the whole studio is stopped.", fix),
    ...pc.services.map(({ service, label }) =>
      item(`service:${service}`, "services", "unknown", `${label} has stopped`, "It runs in Docker Desktop."),
    ),
  ];
}

function driveItem({ freeBytes, totalBytes }: NonNullable<PcHealth["drive"]>): HealthItem {
  const free = `${formatFileSize(freeBytes)} free`;
  const of = `Of ${formatFileSize(totalBytes)} on the drive of this PC that holds the studio's files.`;
  if (freeBytes >= DISK_LOW) return item("disk:pc", "disk", "ok", free, of);
  const full = freeBytes < DISK_FULL;
  const title = `This PC's drive is ${full ? "almost full" : "filling up"}: ${free}`;
  const more = full ? " A film may stop halfway, and Docker may stop too." : "";
  return item("disk:pc", "disk", full ? "critical" : "warning", title, of + more, "Make room on that drive: empty the Recycle Bin, or move large files away.");
}

/** Without an answer of the studio: what that means, seen from here. */
function awayItem(words: string, refused: boolean, pc: PcHealth | null): HealthItem | null {
  if (refused) {
    return item("studio", "services", "critical", "The studio did not let the console look", words, "Close theStudio and open it again.");
  }
  if (pc) {
    // Docker names what stopped. If nothing did, only the way to it is broken.
    const down = pc.docker !== "running" || pc.services.some(({ service, state }) => state !== "running" && !SIDE_SERVICES.has(service));
    return down
      ? null
      : item("studio", "services", "critical", "The studio does not answer", `All its parts are running. ${words}`, "Wait a minute. If this stays, choose Stop studio and then Start studio in the menu of theStudio's icon next to the clock.");
  }
  return item(
    "studio",
    "services",
    "critical",
    "The studio does not answer",
    `Something on the PC that runs it has stopped. This page is open in a browser, which can't see which part. ${words}`,
    "Open theStudio's own window on that PC: its Health page names the part that stopped.",
  );
}

const WORSE = { critical: 3, warning: 2, unknown: 1, ok: 0 } as const;

/** Everything that is known, each thing once. `pc` is null in a browser. */
export function healthItems(studio: StudioAnswer, pc: PcHealth | null): HealthItem[] {
  const seen = new Map<string, HealthItem>();
  for (const one of pc ? services(pc) : []) seen.set(one.id, one);
  if ("away" in studio) {
    const away = awayItem(studio.words, studio.refused, pc);
    if (away) seen.set(away.id, away);
  } else {
    for (const one of studio.items) {
      const docker = seen.get(one.id);
      // Docker knows best that something stopped; the studio, whether what runs does its work.
      const better =
        !docker || (one.state !== "unknown" && (WORSE[one.state] > WORSE[docker.state] || docker.state === "ok"));
      if (better) seen.set(one.id, one);
    }
  }
  if (pc?.drive) seen.set("disk:pc", driveItem(pc.drive));
  return [...seen.values()];
}

export const needsAttention = (one: HealthItem): boolean => one.state === "critical" || one.state === "warning";

export function attentionList(items: HealthItem[]): HealthItem[] {
  return items.filter(needsAttention).sort((a, b) => WORSE[b.state] - WORSE[a.state]);
}

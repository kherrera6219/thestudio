/** What the parts of an update share: how far it got, what comes of it, and what it needs. */
import type { StackPaths } from "./factory-stack";
import type { RunOptions, RunResult } from "./run-command";
import { compareBuilds, type Build } from "./stack-version";

type Phase = "copying" | "switching" | "rolling_back" | "stuck" | "went_back" | "done";

export type UpgradeState = {
  format: 1;
  phase: Phase;
  from: Build;
  to: Build;
  /** The studio's database, its copy, and the name the changed one gets when going back. */
  database: string;
  copy: string;
  failed: string;
  copyMade: boolean;
  startedAt: string;
  tries: number;
  /** Why it stopped or went back, in words for the person. */
  reason: string;
  notes: string[];
};

export type Outcome =
  /** The app's own services run. */
  | { result: "started"; updated: boolean }
  /** The update did not begin; the older services run as before. */
  | { result: "kept_old"; from: Build; reason: string }
  /** The new services did not start; the older ones run again with their data. `before`: this
   * was found out at an earlier start. */
  | { result: "went_back"; from: Build; reason: string; notes: string[]; before: boolean }
  /** Nothing runs. `kept` tells where the copies are, when there are any. */
  | { result: "failed"; from: Build | null; reason: string; kept: string[]; canRetry: boolean };

export type UpgradeSteps = {
  /** The app's data folder; everything here is kept in `upgrade` inside it. */
  dataDir: string;
  envPath: string;
  build: Build;
  /** The Compose files of this app. Read after `images` and `configure`. */
  stack: () => StackPaths;
  docker: (args: string[], options?: Omit<RunOptions, "env">) => Promise<RunResult>;
  /** Makes sure this app's images are on the PC. */
  images: () => Promise<boolean>;
  /** Encrypts readable keys, so that no copy holds any. */
  protectKeys: () => void;
  /** Writes or updates backend.env. False when the person closed the first window. */
  configure: () => Promise<boolean>;
  /** Starts these services and waits until the studio is ready. */
  start: (stack: StackPaths) => Promise<boolean>;
  /** Waits until services that were just started are ready. */
  waitReady: () => Promise<boolean>;
  isReady: () => Promise<boolean>;
  log: (line: string) => void;
  progress: (text: string) => void;
  /** Free space on the PC's own disk, which also holds Docker's. */
  freeBytes: () => number;
  /** Where Windows keeps the installer of the program that is installed now. */
  installerFile?: string;
  now?: () => Date;
  sleep?: (ms: number) => Promise<void>;
};

export type Container = { id: string; service: string; image: string; build: Build };

/** Written for the person. */
export class Problem extends Error {}

export const DOCKER_MS = 30_000;
export const STOP_MS = 5 * 60_000;

export const words = (error: unknown) => (error instanceof Error ? error.message : String(error));
export const same = (a: Build, b: Build) => compareBuilds(a, b) !== "different";

export function lastLines(output: string): string {
  return output.trim().split("\n").slice(-3).join(" | ") || "no output";
}

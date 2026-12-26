/**
 * Updates the studio's services with a safety copy, and goes back when the new ones do not start.
 *
 * Runs when the app finds services of another build than its own. In this order:
 *
 *   1. download the new images; the older services keep running until that is done
 *   2. keep the old Compose files, settings, keys and images           (`upgrade/safety`)
 *   3. bring the settings up to date, stop the services, copy the database (state `copying`)
 *   4. start the new services, which bring the data up to date         (state `switching`)
 *   5. healthy: done. Not healthy: put everything of step 2 and 3 back (`rolling_back`),
 *      start the old services and leave them running                   (`went_back`)
 *
 * `upgrade/state.json` says how far it got, so a power cut at any moment is taken up at the next
 * start. Up to step 4 nothing has changed for the old version, and going back is starting it.
 *
 * The copy of the database is a second database beside the first (`ulr_before_update_<time>`).
 * Going back swaps the names, and only when the new version had changed the layout of the data:
 * the changed database stays as `ulr_failed_update_<time>`. What was spent and logged after the
 * copy was made is carried over first, so neither the caps nor the activity log lose anything.
 * Nothing is deleted until a later update has worked.
 *
 * What this does not undo: the desktop program itself (the person runs the installer of the
 * version before, which is kept in `upgrade/good`), and a release that changes how Redis or the
 * media store keep their files. docs/ELECTRON_INSTALLER.md has the whole story.
 */
import fs from "fs";
import path from "path";

import { upsertEnvValues, writeEnvFile } from "./env-generator";
import {
  COMPOSE_PROJECT, SERVICE_IMAGES, composeBase, keptImage, parseEnvText, type StackPaths,
} from "./factory-stack";
import { imagesOverlay } from "./image-manifest";
import type { RunOptions, RunResult } from "./run-command";
import { secretsPath } from "./secrets";
import { COMMIT_LABEL, VERSION_LABEL, compareBuilds, describeBuild, makeBuild, type Build } from "./stack-version";

export type Phase = "copying" | "switching" | "rolling_back" | "stuck" | "went_back" | "done";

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

type Container = { id: string; service: string; image: string; build: Build };

/** Written for the person. */
class Problem extends Error {}

const DOCKER_MS = 30_000;
const STOP_MS = 5 * 60_000;
const COPY_MS = 30 * 60_000;
/** A database that was cut off first reads its journal. */
const DATABASE_WAIT_MS = 10 * 60_000;
/** Beside the copy: what an update writes while it changes the data. */
const SPARE_BYTES = 500_000_000;
const KEEP_COPY_MS = 14 * 24 * 60 * 60_000;
/** A PC that goes down in every try must not try for ever. */
const MAX_TRIES = 3;
/** They hold the data and are the same before and after. Everything else stops. */
const DATA_SERVICES = new Set(["postgres", "redis", "object-store", "jaeger"]);

const PSQL = 'psql -X -q -At -v ON_ERROR_STOP=1 -U "${POSTGRES_USER:-postgres}"';
const RUN_SQL = `printf '%s\\n' "$2" | ${PSQL} -d "$1" -f -`;
/** Marks a line of the answer; Compose and psql print warnings in between. */
const MARK = "~";

const words = (error: unknown) => (error instanceof Error ? error.message : String(error));
const same = (a: Build, b: Build) => compareBuilds(a, b) !== "different";
const gigabytes = (bytes: number) => `${(bytes / 1e9).toFixed(1)} GB`;

function lastLines(output: string): string {
  return output.trim().split("\n").slice(-3).join(" | ") || "no output";
}

function readJson<T>(file: string): T | null {
  try {
    return JSON.parse(fs.readFileSync(file, "utf-8")) as T;
  } catch {
    return null;
  }
}

function writeWhole(file: string, text: string | Buffer): void {
  const partial = `${file}.partial`;
  fs.writeFileSync(partial, text, { mode: 0o600, flush: true });
  fs.renameSync(partial, file);
}

/** Puts a finished folder in the place of another, so that there is never half of one. */
function swapFolder(fresh: string, place: string): void {
  fs.rmSync(place, { recursive: true, force: true });
  fs.renameSync(fresh, place);
}

export class Upgrade {
  private readonly dir: string;
  private readonly safety: string;
  private readonly good: string;

  constructor(private readonly steps: UpgradeSteps) {
    this.dir = path.join(steps.dataDir, "upgrade");
    this.safety = path.join(this.dir, "safety");
    this.good = path.join(this.dir, "good");
  }

  // ── What is going on ───────────────────────────────────────────────────

  state(): UpgradeState | null {
    const state = readJson<UpgradeState>(path.join(this.dir, "state.json"));
    return state?.format === 1 ? state : null;
  }

  /** The update to this app that failed: the older version runs until the person tries again. */
  wentBack(): UpgradeState | null {
    const state = this.state();
    return state?.phase === "went_back" && same(state.to, this.steps.build) ? state : null;
  }

  /** The Compose files of the services that should run: the older version's after going back. */
  stack(): StackPaths {
    return (this.wentBack() && this.oldStack()) || this.steps.stack();
  }

  /** Lets the next start try the update again. */
  forgetFailure(): void {
    if (this.wentBack()) this.clear();
  }

  /** The installer of the program that ran before, when it is still on this PC. */
  previousInstaller(): string | null {
    const from = this.wentBack()?.from;
    if (!from) return null;
    for (const folder of [this.good, path.join(this.dir, "installed")]) {
      const build = this.buildOf(folder);
      const file = path.join(folder, "installer.exe");
      if (build && same(build, from) && fs.existsSync(file)) return file;
    }
    return null;
  }

  // ── The way through ────────────────────────────────────────────────────

  async run(): Promise<Outcome> {
    let state = this.state();
    const { build, log } = this.steps;
    fs.mkdirSync(this.dir, { recursive: true });

    if (state?.phase === "copying") {
      log("an update was cut off while it made its copy; nothing had changed yet");
      this.restoreFiles(false);
      this.clear();
      state = null;
    }
    if (state && (state.phase === "rolling_back" || state.phase === "stuck")) {
      log(`going back to ${describeBuild(state.from)} was not finished; it goes on`);
      return this.goBack(state);
    }
    if (state?.phase === "switching") {
      if (same(state.from, build)) {
        // The person installed the older version again half way.
        return this.goBack({ ...state, reason: state.reason || "the older version was installed again" });
      }
      if (state.tries >= MAX_TRIES) {
        return this.goBack({ ...state, reason: `the update was cut off ${state.tries} times` });
      }
      log(`the update from ${describeBuild(state.from)} was cut off; it goes on`);
      return this.switchOver({ ...state, to: build });
    }
    if (state?.phase === "went_back") {
      const old = this.oldStack();
      if (same(state.to, build) && old) {
        return (await this.steps.start(old))
          ? { result: "went_back", from: state.from, reason: state.reason, notes: [], before: true }
          : this.failure(state, "The older services did not start.");
      }
      this.clear();
    }

    let from: Build | null = null;
    let containers: Container[] = [];
    if (fs.existsSync(this.steps.envPath)) {
      try {
        containers = await this.containers();
      } catch (error) {
        return { result: "failed", from: null, reason: words(error), kept: [], canRetry: true };
      }
      from = this.installed(containers);
    }
    return from && !same(from, build) ? this.update(from, containers) : this.plainStart();
  }

  private async plainStart(): Promise<Outcome> {
    const { configure, images, start, stack } = this.steps;
    if (!(await configure()) || !(await images()) || !(await start(stack()))) {
      return { result: "failed", from: null, reason: "", kept: [], canRetry: true };
    }
    this.keepGood();
    await this.dropOldCopy();
    return { result: "started", updated: false };
  }

  private async update(from: Build, containers: Container[]): Promise<Outcome> {
    const { log, progress, build } = this.steps;
    log(`updating the services from ${describeBuild(from)} to ${describeBuild(build)}`);
    // First, because it is the long part and the older services can go on meanwhile.
    if (!(await this.steps.images())) {
      return this.keepOld(from, containers, "The new version could not be downloaded.");
    }

    const at = this.steps.now?.() ?? new Date();
    const stamp = at.toISOString().replace(/\D/g, "").slice(0, 14);
    const env = parseEnvText(fs.readFileSync(this.steps.envPath, "utf-8"));
    const database = env.POSTGRES_DB || "ulr";
    const state: UpgradeState = {
      format: 1, phase: "copying", from, to: build, database,
      copy: `${database.slice(0, 30)}_before_update_${stamp}`,
      failed: `${database.slice(0, 30)}_failed_update_${stamp}`,
      copyMade: false, startedAt: at.toISOString(), tries: 0, reason: "", notes: [],
    };
    try {
      if (!/^[a-z_][a-z0-9_]*$/.test(database)) throw new Problem(`The database's name ${database} is not usable.`);
      progress("Keeping a copy of the version you have…");
      await this.keepOldVersion(from, containers);
      this.write(state);
      if (!(await this.steps.configure())) throw new Problem("The settings could not be brought up to date.");
      progress("Copying the studio's data, in case the update does not work…");
      await this.stopServices(containers);
      await this.copyDatabase(state);
    } catch (error) {
      log(`the update did not begin: ${words(error)}`);
      if (this.state()?.phase === "copying") {
        this.restoreFiles(false);
        await this.drop([state.copy]).catch((problem: unknown) => log(`could not remove the unfinished copy: ${words(problem)}`));
        this.clear();
      }
      return this.keepOld(from, containers, words(error));
    }
    return this.switchOver({ ...state, copyMade: true });
  }

  private async switchOver(before: UpgradeState): Promise<Outcome> {
    const state: UpgradeState = { ...before, phase: "switching", tries: before.tries + 1 };
    this.write(state);
    if (!(await this.steps.configure()) || !(await this.steps.images()) || !(await this.steps.start(this.steps.stack()))) {
      return this.goBack({ ...state, reason: "The new version's services did not start." });
    }
    this.write({ ...state, phase: "done" });
    this.keepGood();
    try {
      await this.dropCopies(state.copy);
    } catch (error) {
      this.steps.log(`copies from earlier updates could not be removed: ${words(error)}`);
    }
    this.steps.log(`updated to ${describeBuild(state.to)}`);
    return { result: "started", updated: true };
  }

  /** Nothing has changed for the older version: let it run on, or start it as it was. */
  private async keepOld(from: Build, containers: Container[], reason: string): Promise<Outcome> {
    if (!(await this.steps.isReady())) {
      const failed: Outcome = { result: "failed", from, reason, kept: [], canRetry: true };
      if (containers.length === 0) return failed;
      const started = await this.steps.docker(["start", ...containers.map(({ id }) => id)], { timeoutMs: STOP_MS });
      if (started.code !== 0 || !(await this.steps.waitReady())) return failed;
    }
    return { result: "kept_old", from, reason };
  }

  /** Every part can be done again, so a power cut or a second try only goes on from here. */
  private async goBack(before: UpgradeState): Promise<Outcome> {
    const { log, progress, build } = this.steps;
    const state: UpgradeState = { ...before, phase: "rolling_back" };
    log(`going back to ${describeBuild(state.from)}: ${state.reason}`);
    try {
      this.write(state);
      progress(`Going back to version ${state.from.version}…`);
      await this.stopServices(await this.containers());
      this.restoreFiles(true);
      if (state.copyMade) {
        // This app's files with the older settings: the database takes the older password over.
        await this.startDatabase();
        state.notes = [...new Set([...state.notes, ...(await this.swapBack(state))])];
        this.write(state);
      }
      const reinstalled = same(state.from, build);
      const old = reinstalled ? this.steps.stack() : this.oldStack();
      if (!old) {
        throw new Problem(
          `Your data is as it was, but the files to start version ${state.from.version} are not on this PC any more.`,
        );
      }
      if (reinstalled && !(await this.steps.configure() && await this.steps.images())) {
        throw new Problem("The older version could not be prepared.");
      }
      if (!(await this.steps.start(old))) throw new Problem("The older services did not start either.");
      if (reinstalled) {
        this.clear();
        this.keepGood();
        return { result: "started", updated: false };
      }
      this.write({ ...state, phase: "went_back" });
      if (!this.goodIs(state.from)) this.keepAs(state.from, path.join(this.safety, "deploy"), old.imagesFile, null);
      log(`version ${describeBuild(state.from)} runs again`);
      return { result: "went_back", from: state.from, reason: state.reason, notes: state.notes, before: false };
    } catch (error) {
      log(`going back stopped: ${words(error)}`);
      try {
        this.write({ ...state, phase: "stuck" });
      } catch (problem) {
        // The state on the disk is "rolling_back" or earlier, and that is taken up as well.
        log(`the state could not be saved: ${words(problem)}`);
      }
      return this.failure(state, words(error));
    }
  }

  private failure(state: UpgradeState, reason: string): Outcome {
    const kept = [
      `The settings and program files of version ${state.from.version}: ${this.safety}`,
      ...(state.copyMade ? [`The data from before the update: database ${state.copy} or ${state.database} in Docker`] : []),
      `Your backups: ${path.join(this.steps.dataDir, "output", "backups")}`,
    ];
    return { result: "failed", from: state.from, reason: `${state.reason} ${reason}`.trim(), kept, canRetry: true };
  }

  // ── State and files ────────────────────────────────────────────────────

  private write(state: UpgradeState): void {
    writeWhole(path.join(this.dir, "state.json"), `${JSON.stringify(state, null, 2)}\n`);
  }

  private clear(): void {
    fs.rmSync(path.join(this.dir, "state.json"), { force: true });
  }

  private buildOf(folder: string): Build | null {
    const build = readJson<{ version?: unknown; commit?: unknown }>(path.join(folder, "build.json"));
    if (build) return makeBuild(build.version, build.commit);
    try {
      // The installer's own copy of a version that kept none (build/installer.nsh).
      return makeBuild(fs.readFileSync(path.join(folder, "version.txt"), "utf-8"), "");
    } catch {
      return null;
    }
  }

  private goodIs(build: Build): boolean {
    const good = this.buildOf(this.good);
    return good !== null && good.version === build.version && good.commit === build.commit;
  }

  /** After a healthy start: what it takes to run this version again once another is installed. */
  private keepGood(): void {
    const { build, installerFile } = this.steps;
    if (this.goodIs(build)) return;
    const { deployDir, imagesFile } = this.steps.stack();
    this.keepAs(build, deployDir, imagesFile, installerFile ?? null);
    fs.rmSync(path.join(this.dir, "installed"), { recursive: true, force: true });
  }

  private keepAs(build: Build, deployDir: string, imagesFile: string | undefined, installer: string | null): void {
    const fresh = `${this.good}.new`;
    try {
      fs.rmSync(fresh, { recursive: true, force: true });
      fs.mkdirSync(fresh, { recursive: true });
      fs.cpSync(deployDir, path.join(fresh, "deploy"), { recursive: true });
      if (imagesFile) fs.copyFileSync(imagesFile, path.join(fresh, "images.json"));
      const program = installer ?? path.join(this.dir, "installed", "installer.exe");
      if (fs.existsSync(program)) {
        try {
          fs.copyFileSync(program, path.join(fresh, "installer.exe"));
        } catch (error) {
          fs.rmSync(path.join(fresh, "installer.exe"), { force: true });
          this.steps.log(`the installer of this version could not be kept: ${words(error)}`);
        }
      }
      writeWhole(path.join(fresh, "build.json"), JSON.stringify(build));
      swapFolder(fresh, this.good);
    } catch (error) {
      // The next healthy start tries again; until then an update can still undo the data.
      this.steps.log(`the files of this version could not be kept: ${words(error)}`);
    }
  }

  /** The version that is installed now: what its containers say, or else its settings. */
  private installed(containers: Container[]): Build | null {
    const container =
      containers.find(({ service }) => service === "orchestrator") ??
      containers.find(({ service }) => service === "api-gateway");
    if (container?.build.version) return container.build;
    // Images from before 2.4.0 don't say what they are.
    const tag = parseEnvText(fs.readFileSync(this.steps.envPath, "utf-8")).FACTORY_IMAGE_TAG ?? "";
    const version = /^v(\d+\.\d+\.\d+.*)$/.exec(tag)?.[1] ?? "";
    if (!version) return null;
    const good = this.buildOf(this.good);
    return !container && good?.version === version ? good : makeBuild(version, "");
  }

  private async keepOldVersion(from: Build, containers: Container[]): Promise<void> {
    const { envPath, log } = this.steps;
    this.steps.protectKeys();
    const fresh = `${this.safety}.new`;
    fs.rmSync(fresh, { recursive: true, force: true });
    fs.mkdirSync(fresh, { recursive: true });
    fs.copyFileSync(envPath, path.join(fresh, "backend.env"));
    if (fs.existsSync(secretsPath(envPath))) {
      fs.copyFileSync(secretsPath(envPath), path.join(fresh, "backend.secrets"));
    }
    writeWhole(path.join(fresh, "build.json"), JSON.stringify(from));

    const source = [this.good, this.safety, path.join(this.dir, "installed")].find((folder) => {
      const build = this.buildOf(folder);
      return build && same(build, from) && fs.existsSync(path.join(folder, "deploy", "docker-compose.yaml"));
    });
    let images: Record<string, string> = {};
    if (source) {
      fs.cpSync(path.join(source, "deploy"), path.join(fresh, "deploy"), { recursive: true });
      const listed = readJson<{ services: Record<string, { image: string }> }>(path.join(source, "images.json"));
      images = Object.fromEntries(Object.entries(listed?.services ?? {}).map(([name, { image }]) => [name, image]));
    } else {
      log(`the Compose files of ${describeBuild(from)} are not on this PC: going back would restore the data only`);
    }
    // By the id the containers have: the name may already belong to the new build.
    for (const { service, image } of containers) {
      if (!(SERVICE_IMAGES as readonly string[]).includes(service)) continue;
      const tagged = await this.steps.docker(["tag", image, keptImage(service)], { timeoutMs: DOCKER_MS });
      if (tagged.code !== 0) throw new Problem(`The older version's ${service} could not be kept (${lastLines(tagged.output)}).`);
      images[service] = keptImage(service);
    }
    if (Object.keys(images).length > 0) fs.writeFileSync(path.join(fresh, "images.json"), imagesOverlay(images));
    swapFolder(fresh, this.safety);
  }

  private oldStack(): StackPaths | null {
    const deployDir = path.join(this.safety, "deploy");
    if (!fs.existsSync(path.join(deployDir, "docker-compose.yaml"))) return null;
    const imagesFile = path.join(this.safety, "images.json");
    return { deployDir, envPath: this.steps.envPath, ...(fs.existsSync(imagesFile) ? { imagesFile } : {}) };
  }

  /** The settings and keys as they were. `moved`: the older version now runs from its copy. */
  private restoreFiles(moved: boolean): void {
    const { envPath } = this.steps;
    const env = path.join(this.safety, "backend.env");
    if (!fs.existsSync(env)) throw new Problem(`The older settings are missing from ${this.safety}.`);
    const now = fs.existsSync(envPath) ? parseEnvText(fs.readFileSync(envPath, "utf-8")) : {};
    const secrets = path.join(this.safety, "backend.secrets");
    if (fs.existsSync(secrets)) writeWhole(secretsPath(envPath), fs.readFileSync(secrets));
    writeEnvFile(envPath, fs.readFileSync(env, "utf-8"));
    if (!moved) return;
    // The certificates may be new ones, and the running database needs those of now.
    const certificates = ["FACTORY_POSTGRES_CERTS", "FACTORY_REDIS_CERTS"].filter((name) => now[name]);
    const deployDir = path.join(this.safety, "deploy");
    upsertEnvValues(envPath, {
      ...(fs.existsSync(deployDir) ? { COMPOSE_PROJECT_DIR: deployDir } : {}),
      ...Object.fromEntries(certificates.map((name) => [name, now[name]])),
    });
  }

  // ── Containers ─────────────────────────────────────────────────────────

  private async containers(): Promise<Container[]> {
    const { docker } = this.steps;
    const listed = await docker(
      ["ps", "-aq", "--no-trunc", "--filter", `label=com.docker.compose.project=${COMPOSE_PROJECT}`],
      { timeoutMs: DOCKER_MS },
    );
    if (listed.code !== 0) throw new Problem(`Docker did not answer (${lastLines(listed.output)}).`);
    const ids = listed.output.split(/\s+/).filter((id) => /^[0-9a-f]{12,64}$/.test(id));
    if (ids.length === 0) return [];
    const shown = await docker(
      ["inspect", "--format", "{{.Id}} {{.Image}} {{json .Config.Labels}}", ...ids],
      { timeoutMs: DOCKER_MS },
    );
    if (shown.code !== 0) throw new Problem(`Docker did not answer (${lastLines(shown.output)}).`);
    return shown.output.split("\n").flatMap((line) => {
      const [, id, image, text] = /^([0-9a-f]+) (\S+) (\{.*\})\s*$/.exec(line) ?? [];
      if (!id) return [];
      const labels = JSON.parse(text) as Record<string, string>;
      const service = labels["com.docker.compose.service"] ?? "";
      return [{ id, image, service, build: makeBuild(labels[VERSION_LABEL], labels[COMMIT_LABEL]) }];
    });
  }

  private async stopServices(containers: Container[]): Promise<void> {
    const ids = containers.filter(({ service }) => !DATA_SERVICES.has(service)).map(({ id }) => id);
    if (ids.length === 0) return;
    // The time compose gives a running shoot to end and to write down what it spent.
    const stopped = await this.steps.docker(["stop", "-t", "60", ...ids], { timeoutMs: STOP_MS });
    if (stopped.code !== 0) throw new Problem(`The services could not be stopped (${lastLines(stopped.output)}).`);
  }

  // ── Database ───────────────────────────────────────────────────────────

  private async inDatabase(command: string[], timeoutMs = DOCKER_MS): Promise<RunResult> {
    return this.steps.docker([...composeBase(this.steps.stack()), "exec", "-T", "postgres", ...command], { timeoutMs });
  }

  /** Runs SQL and returns the lines it marked with `~`. */
  private async sql(database: string, script: string, timeoutMs = COPY_MS): Promise<string[]> {
    const answer = await this.inDatabase(["sh", "-c", RUN_SQL, "sh", database, script], timeoutMs);
    if (answer.code !== 0) throw new Problem(`The database refused (${lastLines(answer.output)}).`);
    return answer.output.split(/\r?\n/).filter((line) => line.startsWith(MARK)).map((line) => line.slice(MARK.length));
  }

  private async startDatabase(keepContainer = false): Promise<void> {
    const started = await this.steps.docker(
      [
        ...composeBase(this.steps.stack()), "up", "-d", "--no-build", "--no-deps",
        ...(keepContainer ? ["--no-recreate"] : []), "postgres",
      ],
      { timeoutMs: STOP_MS },
    );
    if (started.code !== 0) throw new Problem(`The database did not start (${lastLines(started.output)}).`);
    const sleep = this.steps.sleep ?? ((ms: number) => new Promise((resolve) => setTimeout(resolve, ms)));
    const until = Date.now() + DATABASE_WAIT_MS;
    // Over the network: while the container prepares itself, only its own socket answers.
    while ((await this.inDatabase(["pg_isready", "-q", "-h", "localhost"])).code !== 0) {
      if (Date.now() > until) throw new Problem("The database did not become ready.");
      await sleep(2000);
    }
  }

  private async databases(): Promise<string[]> {
    return this.sql("template1", `SELECT '${MARK}' || datname FROM pg_database WHERE NOT datistemplate;`);
  }

  /** What must be the same in the copy. */
  private async contents(database: string): Promise<string> {
    const tables = await this.sql(
      database,
      `SELECT '${MARK}' || t FROM unnest(ARRAY['productions', 'studio_spend_reservations', 'studio_audit', ` +
        `'schema_migrations']) t WHERE to_regclass(t) IS NOT NULL;`,
    );
    const counts = tables.map((table) => `SELECT '${MARK}${table} ' || count(*) FROM ${table};`);
    return counts.length === 0 ? "" : (await this.sql(database, counts.join("\n"))).join(", ");
  }

  private async copyDatabase(state: UpgradeState): Promise<void> {
    const { database, copy } = state;
    await this.startDatabase(true);
    const there = await this.databases();
    if (!there.includes(database)) throw new Problem(`The studio's database ${database} is not there.`);
    if (there.includes(copy)) await this.drop([copy]);

    const [size] = await this.sql("template1", `SELECT '${MARK}' || pg_database_size('${database}');`);
    const disk = await this.inDatabase(["sh", "-c", `df -Pk "\${PGDATA:-/var/lib/postgresql/data}" | awk 'NR==2{print "${MARK}" $4}'`]);
    const inDocker = Number(/^~(\d+)\s*$/m.exec(disk.output)?.[1] ?? NaN) * 1024;
    // Docker's own disk says how large it may grow, the PC's says whether it can.
    const free = Math.min(...[inDocker, this.steps.freeBytes()].filter(Number.isFinite));
    // Once for the copy, and once for an update that writes every row anew.
    const needed = Number(size) * 2 + SPARE_BYTES;
    if (free < needed) {
      throw new Problem(
        `There is not enough free disk space for the safety copy: it needs ${gigabytes(needed)} and ` +
          `${gigabytes(free)} is free. Make room, then start the app again.`,
      );
    }
    await this.sql(
      "template1",
      [
        this.disconnect(database),
        `CREATE DATABASE "${copy}" TEMPLATE "${database}" STRATEGY FILE_COPY;`,
        `REVOKE CONNECT ON DATABASE "${copy}" FROM PUBLIC;`,
      ].join("\n"),
    );
    if ((await this.contents(copy)) !== (await this.contents(database))) {
      throw new Problem("The safety copy of the data is not complete.");
    }
    this.steps.log(`the data was copied to the database ${copy}`);
  }

  private disconnect(database: string): string {
    return `SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE datname = '${database}' AND pid <> pg_backend_pid();`;
  }

  private async drop(names: string[]): Promise<void> {
    const drops = names.map((name) => `DROP DATABASE IF EXISTS "${name}" WITH (FORCE);`);
    if (drops.length > 0) await this.sql("template1", drops.join("\n"));
  }

  /** The copies earlier updates left, once an update has worked. */
  private async dropCopies(except: string): Promise<void> {
    const made = /_(before|failed)_update_\d{14}$/;
    await this.drop((await this.databases()).filter((name) => made.test(name) && name !== except));
  }

  private async dropOldCopy(): Promise<void> {
    const state = this.state();
    const now = (this.steps.now?.() ?? new Date()).getTime();
    if (state?.phase !== "done" || now - Date.parse(state.startedAt) < KEEP_COPY_MS) return;
    try {
      await this.dropCopies("");
      this.clear();
    } catch (error) {
      this.steps.log(`the copy from the last update could not be removed: ${words(error)}`);
    }
  }

  /** Which updates of its layout a database has had. */
  private async layout(database: string): Promise<string> {
    const [table] = await this.sql(database, `SELECT '${MARK}' || (to_regclass('schema_migrations') IS NOT NULL);`);
    if (table !== "true") return "";
    return (await this.sql(database, `SELECT '${MARK}' || version || ' ' || checksum FROM schema_migrations ORDER BY version;`)).join("\n");
  }

  /** Puts the data as it was before the update back in its place. Returns notes for the person. */
  private async swapBack({ database, copy, failed }: UpgradeState): Promise<string[]> {
    const there = await this.databases();
    const notes: string[] = [];
    if (!there.includes(copy)) {
      if (there.includes(database)) return notes; // swapped before
      throw new Problem(`Neither the studio's database ${database} nor its copy ${copy} is there.`);
    }
    if (there.includes(database)) {
      if ((await this.layout(database)) === (await this.layout(copy))) {
        // The older version can open it as it is, with everything that happened since.
        this.steps.log("the update had not changed the data");
        return notes;
      }
      notes.push(...(await this.carryOver(database, copy)));
      await this.sql("template1", `${this.disconnect(database)}\nALTER DATABASE "${database}" RENAME TO "${failed}";`);
    }
    await this.sql(
      "template1",
      `${this.disconnect(copy)}\nGRANT CONNECT ON DATABASE "${copy}" TO PUBLIC;\nALTER DATABASE "${copy}" RENAME TO "${database}";`,
    );
    this.steps.log(`the data from before the update is back; the changed data is kept as ${failed}`);
    return notes;
  }

  /** Adds to the copy what the new version wrote after it was made. Can be done again. */
  private async carryOver(newer: string, older: string): Promise<string[]> {
    const notes: string[] = [];
    const [now, before] = [await this.columns(newer), await this.columns(older)];
    /** Columns that both know. */
    const shared = (table: string) => (before[table] ?? []).filter((name) => now[table]?.includes(name));
    const fetch = (into: string, table: string, names: string[], where = "") => {
      const inner = `COPY (SELECT ${names.map((name) => `\\"${name}\\"`).join(", ")} FROM ${table}${where}) TO STDOUT`;
      return `\\copy ${into} (${list(names)}) from program '${PSQL} -d ${newer} -c "${inner}"'`;
    };
    const list = (names: string[]) => names.map((name) => `"${name}"`).join(", ");
    const temporary = (name: string, table: string) =>
      `CREATE TEMP TABLE ${name} ON COMMIT DROP AS SELECT * FROM ${table} LIMIT 0;`;

    const films = shared("productions");
    if (films.length > 0) {
      const [added, changed] = await this.newerFilms(newer, older);
      if (added > 0) {
        try {
          await this.sql(older, [
            "BEGIN;",
            temporary("newer", "productions"),
            fetch("newer", "productions", films),
            // Its spending is added with the spend record.
            films.includes("cost_actual_usd") ? "UPDATE newer SET cost_actual_usd = 0;" : "",
            `INSERT INTO productions (${list(films)}) SELECT ${list(films)} FROM newer n ` +
              "WHERE NOT EXISTS (SELECT 1 FROM productions p WHERE p.production_id = n.production_id);",
            "COMMIT;",
          ].join("\n"));
        } catch (error) {
          this.steps.log(`films of the new version could not be carried over: ${words(error)}`);
          notes.push(`${added} film(s) that were started in the new version are only in the kept copy.`);
        }
      }
      if (changed > 0) notes.push(`Changes to ${changed} film(s) in the new version are only in the kept copy.`);
    }

    const spend = shared("studio_spend_reservations");
    if (spend.length > 0) {
      await this.sql(older, [
        "BEGIN;",
        temporary("newer", "studio_spend_reservations"),
        fetch("newer", "studio_spend_reservations", spend),
        // As in a restore (studio_backup.py): a closed row is never opened, and never counts for less.
        "DELETE FROM newer n USING studio_spend_reservations r WHERE r.reservation_id = n.reservation_id " +
          "AND r.status <> 'reserved' AND NOT (n.status = 'settled' AND n.actual_usd > COALESCE(r.actual_usd, 0));",
        "UPDATE newer n SET production_id = NULL WHERE NOT EXISTS " +
          "(SELECT 1 FROM productions p WHERE p.production_id = n.production_id);",
        "UPDATE productions p SET cost_actual_usd = p.cost_actual_usd + later.usd FROM (" +
          "SELECT n.production_id, SUM(n.actual_usd - CASE WHEN r.status = 'settled' THEN COALESCE(r.actual_usd, 0) ELSE 0 END) AS usd " +
          "FROM newer n LEFT JOIN studio_spend_reservations r USING (reservation_id) WHERE n.status = 'settled' " +
          "GROUP BY n.production_id) later WHERE p.production_id = later.production_id AND later.usd > 0;",
        "DELETE FROM studio_spend_reservations r USING newer n WHERE r.reservation_id = n.reservation_id;",
        `INSERT INTO studio_spend_reservations (${list(spend)}) SELECT ${list(spend)} FROM newer;`,
        "COMMIT;",
      ].join("\n"));
    }

    const log = shared("studio_audit");
    if (log.length > 0) {
      const [last] = await this.sql(older, `SELECT '${MARK}' || COALESCE(max(seq), 0) FROM studio_audit;`);
      const newest = (database: string) =>
        this.sql(database, `SELECT '${MARK}' || hash FROM studio_audit WHERE seq = ${Number(last)};`);
      if ((await newest(newer))[0] !== (await newest(older))[0]) {
        throw new Problem("The activity log of the new version does not go on from the one before the update.");
      }
      const head = shared("studio_audit_head");
      await this.sql(older, [
        "BEGIN;",
        fetch("studio_audit", "studio_audit", log, ` WHERE seq > ${Number(last)} ORDER BY seq`),
        temporary("newer", "studio_audit_head"),
        fetch("newer", "studio_audit_head", head),
        `INSERT INTO studio_audit_head (${list(head)}) SELECT ${list(head)} FROM newer n ` +
          "WHERE n.seq > COALESCE((SELECT seq FROM studio_audit_head), 0) ON CONFLICT (only_row) DO UPDATE SET " +
          `${head.filter((name) => name !== "only_row").map((name) => `"${name}" = EXCLUDED."${name}"`).join(", ")};`,
        "COMMIT;",
      ].join("\n"));
    }
    return notes;
  }

  private async columns(database: string): Promise<Record<string, string[]>> {
    const found: Record<string, string[]> = {};
    const lines = await this.sql(
      database,
      `SELECT '${MARK}' || table_name || ' ' || column_name FROM information_schema.columns ` +
        "WHERE table_schema = 'public' AND is_generated = 'NEVER' AND table_name IN " +
        "('productions', 'studio_spend_reservations', 'studio_audit', 'studio_audit_head') ORDER BY ordinal_position;",
    );
    for (const line of lines) {
      const [table, column] = line.split(" ");
      if (/^[a-z_][a-z0-9_]*$/.test(column)) (found[table] ??= []).push(column);
    }
    return found;
  }

  /** How many films only the newer database has, and how many it changed. */
  private async newerFilms(newer: string, older: string): Promise<[number, number]> {
    const films = async (database: string) => new Map(
      (await this.sql(database, `SELECT '${MARK}' || production_id || ' ' || extract(epoch FROM updated_at) FROM productions;`))
        .map((line) => line.split(" ") as [string, string]),
    );
    const before = await films(older);
    let [added, changed] = [0, 0];
    for (const [id, at] of await films(newer)) {
      if (!before.has(id)) added += 1;
      else if (Number(at) > Number(before.get(id))) changed += 1;
    }
    return [added, changed];
  }
}

export type Words = { title: string; message: string; detail: string };

/** What to tell the person; null when all is well. */
export function outcomeWords(outcome: Outcome, build: Build): Words | null {
  switch (outcome.result) {
    case "started":
      return null;
    case "kept_old":
      return {
        title: "The studio was not updated",
        message: `The update to version ${build.version} did not begin. The studio runs on version ${outcome.from.version} as before.`,
        detail: `${outcome.reason}\n\nNothing was changed. The app tries again at its next start.`,
      };
    case "went_back":
      if (outcome.before) return null; // said then, and asked at the start (main.ts)
      return {
        title: "The update did not work",
        message: `Version ${build.version} did not start, so the studio runs on version ${outcome.from.version} again.`,
        detail: [
          `${outcome.reason} Your films, spending and activity log are as they were.`,
          ...outcome.notes,
          `This window is still the new app, so some things may not work until you put the ${outcome.from.version} app back or the update works.`,
        ].join("\n\n"),
      };
    case "failed":
      if (outcome.kept.length === 0) return null;
      return {
        title: "The update stopped half way",
        message: "Neither the new nor the older version of the studio starts. Nothing was deleted.",
        detail: [
          outcome.reason,
          `What is kept:\n${outcome.kept.map((line) => `- ${line}`).join("\n")}`,
          "What to do: restart the PC, start Docker Desktop, then start this app again; it goes on where it stopped. " +
            `If that does not help, install version ${outcome.from?.version ?? "before this one"} again. ` +
            "Don't uninstall with \"Remove my data\", and don't reset Docker Desktop: your films are in there.",
        ].join("\n\n"),
      };
  }
}

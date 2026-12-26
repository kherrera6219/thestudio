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

import { COMPOSE_PROJECT, parseEnvText, type StackPaths } from "./factory-stack";
import { COMMIT_LABEL, VERSION_LABEL, describeBuild, makeBuild, type Build } from "./stack-version";
import { UpgradeDatabase } from "./upgrade-database";
import { UpgradeFiles } from "./upgrade-files";
import {
  DOCKER_MS,
  Problem,
  STOP_MS,
  lastLines,
  same,
  words,
  type Container,
  type Outcome,
  type UpgradeState,
  type UpgradeSteps,
} from "./upgrade-steps";

const KEEP_COPY_MS = 14 * 24 * 60 * 60_000;
/** A PC that goes down in every try must not try for ever. */
const MAX_TRIES = 3;
/** They hold the data and are the same before and after. Everything else stops. */
const DATA_SERVICES = new Set(["postgres", "redis", "object-store", "jaeger"]);

export class Upgrade {
  private readonly files: UpgradeFiles;
  private readonly database: UpgradeDatabase;

  constructor(private readonly steps: UpgradeSteps) {
    this.files = new UpgradeFiles(steps);
    this.database = new UpgradeDatabase(steps);
  }

  // ── What is going on ───────────────────────────────────────────────────

  state(): UpgradeState | null {
    return this.files.state();
  }

  /** The update to this app that failed: the older version runs until the person tries again. */
  wentBack(): UpgradeState | null {
    return this.files.wentBack();
  }

  /** The Compose files of the services that should run: the older version's after going back. */
  stack(): StackPaths {
    return (this.wentBack() && this.files.oldStack()) || this.steps.stack();
  }

  /** Lets the next start try the update again. */
  forgetFailure(): void {
    if (this.wentBack()) this.files.clear();
  }

  previousInstaller(): string | null {
    return this.files.previousInstaller();
  }

  // ── The way through ────────────────────────────────────────────────────

  async run(): Promise<Outcome> {
    const { build } = this.steps;
    this.files.makeFolder();
    const goneOn = await this.goOn();
    if (goneOn) return goneOn;

    let from: Build | null = null;
    let containers: Container[] = [];
    if (fs.existsSync(this.steps.envPath)) {
      try {
        containers = await this.containers();
      } catch (error) {
        return { result: "failed", from: null, reason: words(error), kept: [], canRetry: true };
      }
      from = this.files.installed(containers);
    }
    return from && !same(from, build) ? this.update(from, containers) : this.plainStart();
  }

  /** Takes up an earlier update where it stopped; null when there is none to go on with. */
  private async goOn(): Promise<Outcome | null> {
    const state = this.files.state();
    const { log } = this.steps;
    switch (state?.phase) {
      case "copying":
        log("an update was cut off while it made its copy; nothing had changed yet");
        this.files.restoreFiles(false);
        this.files.clear();
        return null;
      case "rolling_back":
      case "stuck":
        log(`going back to ${describeBuild(state.from)} was not finished; it goes on`);
        return this.goBack(state);
      case "switching":
        return this.goOnSwitching(state);
      case "went_back":
        return this.startOlder(state);
      default:
        return null;
    }
  }

  private goOnSwitching(state: UpgradeState): Promise<Outcome> {
    const { build, log } = this.steps;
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

  /** After going back, the older version runs until the person tries the update again. */
  private async startOlder(state: UpgradeState): Promise<Outcome | null> {
    const old = this.files.oldStack();
    if (!same(state.to, this.steps.build) || !old) {
      this.files.clear();
      return null;
    }
    return (await this.steps.start(old))
      ? { result: "went_back", from: state.from, reason: state.reason, notes: [], before: true }
      : this.failure(state, "The older services did not start.");
  }

  private async plainStart(): Promise<Outcome> {
    const { configure, images, start, stack } = this.steps;
    if (!(await configure()) || !(await images()) || !(await start(stack()))) {
      return { result: "failed", from: null, reason: "", kept: [], canRetry: true };
    }
    this.files.keepGood();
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
      await this.files.keepOldVersion(from, containers);
      this.files.write(state);
      if (!(await this.steps.configure())) throw new Problem("The settings could not be brought up to date.");
      progress("Copying the studio's data, in case the update does not work…");
      await this.stopServices(containers);
      await this.database.copyDatabase(state);
    } catch (error) {
      log(`the update did not begin: ${words(error)}`);
      if (this.files.state()?.phase === "copying") {
        this.files.restoreFiles(false);
        await this.database.drop([state.copy]).catch((problem: unknown) => log(`could not remove the unfinished copy: ${words(problem)}`));
        this.files.clear();
      }
      return this.keepOld(from, containers, words(error));
    }
    return this.switchOver({ ...state, copyMade: true });
  }

  private async switchOver(before: UpgradeState): Promise<Outcome> {
    const state: UpgradeState = { ...before, phase: "switching", tries: before.tries + 1 };
    this.files.write(state);
    if (!(await this.steps.configure()) || !(await this.steps.images()) || !(await this.steps.start(this.steps.stack()))) {
      return this.goBack({ ...state, reason: "The new version's services did not start." });
    }
    this.files.write({ ...state, phase: "done" });
    this.files.keepGood();
    try {
      await this.database.dropCopies(state.copy);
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
      this.files.write(state);
      progress(`Going back to version ${state.from.version}…`);
      await this.stopServices(await this.containers());
      this.files.restoreFiles(true);
      if (state.copyMade) {
        // This app's files with the older settings: the database takes the older password over.
        await this.database.start();
        state.notes = [...new Set([...state.notes, ...(await this.database.swapBack(state))])];
        this.files.write(state);
      }
      const reinstalled = same(state.from, build);
      const old = reinstalled ? this.steps.stack() : this.files.oldStack();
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
        this.files.clear();
        this.files.keepGood();
        return { result: "started", updated: false };
      }
      this.files.write({ ...state, phase: "went_back" });
      if (!this.files.goodIs(state.from)) this.files.keepAs(state.from, path.join(this.files.safety, "deploy"), old.imagesFile, null);
      log(`version ${describeBuild(state.from)} runs again`);
      return { result: "went_back", from: state.from, reason: state.reason, notes: state.notes, before: false };
    } catch (error) {
      log(`going back stopped: ${words(error)}`);
      try {
        this.files.write({ ...state, phase: "stuck" });
      } catch (problem) {
        // The state on the disk is "rolling_back" or earlier, and that is taken up as well.
        log(`the state could not be saved: ${words(problem)}`);
      }
      return this.failure(state, words(error));
    }
  }

  private failure(state: UpgradeState, reason: string): Outcome {
    const kept = [
      `The settings and program files of version ${state.from.version}: ${this.files.safety}`,
      ...(state.copyMade ? [`The data from before the update: database ${state.copy} or ${state.database} in Docker`] : []),
      `Your backups: ${path.join(this.steps.dataDir, "output", "backups")}`,
    ];
    return { result: "failed", from: state.from, reason: `${state.reason} ${reason}`.trim(), kept, canRetry: true };
  }

  private async dropOldCopy(): Promise<void> {
    const state = this.files.state();
    const now = (this.steps.now?.() ?? new Date()).getTime();
    if (state?.phase !== "done" || now - Date.parse(state.startedAt) < KEEP_COPY_MS) return;
    try {
      await this.database.dropCopies("");
      this.files.clear();
    } catch (error) {
      this.steps.log(`the copy from the last update could not be removed: ${words(error)}`);
    }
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
}

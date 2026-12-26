/** What an update keeps in the folder `upgrade`: how far it got, and the version before (upgrade.ts). */
import fs from "fs";
import path from "path";

import { upsertEnvValues, writeEnvFile } from "./env-generator";
import { SERVICE_IMAGES, keptImage, parseEnvText, type StackPaths } from "./factory-stack";
import { imagesOverlay } from "./image-manifest";
import { secretsPath } from "./secrets";
import { describeBuild, makeBuild, type Build } from "./stack-version";
import {
  DOCKER_MS,
  Problem,
  lastLines,
  same,
  words,
  type Container,
  type UpgradeState,
  type UpgradeSteps,
} from "./upgrade-steps";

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

export class UpgradeFiles {
  private readonly dir: string;
  /** The version before the update. */
  readonly safety: string;
  private readonly good: string;

  constructor(private readonly steps: UpgradeSteps) {
    this.dir = path.join(steps.dataDir, "upgrade");
    this.safety = path.join(this.dir, "safety");
    this.good = path.join(this.dir, "good");
  }

  makeFolder(): void {
    fs.mkdirSync(this.dir, { recursive: true });
  }

  state(): UpgradeState | null {
    const state = readJson<UpgradeState>(path.join(this.dir, "state.json"));
    return state?.format === 1 ? state : null;
  }

  /** The update to this app that failed: the older version runs until the person tries again. */
  wentBack(): UpgradeState | null {
    const state = this.state();
    return state?.phase === "went_back" && same(state.to, this.steps.build) ? state : null;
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

  write(state: UpgradeState): void {
    writeWhole(path.join(this.dir, "state.json"), `${JSON.stringify(state, null, 2)}\n`);
  }

  clear(): void {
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

  goodIs(build: Build): boolean {
    const good = this.buildOf(this.good);
    return good !== null && good.version === build.version && good.commit === build.commit;
  }

  /** After a healthy start: what it takes to run this version again once another is installed. */
  keepGood(): void {
    const { build, installerFile } = this.steps;
    if (this.goodIs(build)) return;
    const { deployDir, imagesFile } = this.steps.stack();
    this.keepAs(build, deployDir, imagesFile, installerFile ?? null);
    fs.rmSync(path.join(this.dir, "installed"), { recursive: true, force: true });
  }

  keepAs(build: Build, deployDir: string, imagesFile: string | undefined, installer: string | null): void {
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
  installed(containers: Container[]): Build | null {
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

  async keepOldVersion(from: Build, containers: Container[]): Promise<void> {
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

  oldStack(): StackPaths | null {
    const deployDir = path.join(this.safety, "deploy");
    if (!fs.existsSync(path.join(deployDir, "docker-compose.yaml"))) return null;
    const imagesFile = path.join(this.safety, "images.json");
    return { deployDir, envPath: this.steps.envPath, ...(fs.existsSync(imagesFile) ? { imagesFile } : {}) };
  }

  /** The settings and keys as they were. `moved`: the older version now runs from its copy. */
  restoreFiles(moved: boolean): void {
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
}

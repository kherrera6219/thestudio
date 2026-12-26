/** Runs the desktop app's own update code once, with `docker` from the PATH, and prints how it ended. */
import fs from "fs";
import path from "path";

import { upsertEnvValues } from "../../../apps/mission-control/electron/env-generator";
import { runCommand } from "../../../apps/mission-control/electron/run-command";
import { composeBase, type StackPaths } from "../../../apps/mission-control/electron/factory-stack";
import { Upgrade } from "../../../apps/mission-control/electron/upgrade";

const [home, version, ...flags] = process.argv.slice(2);
const dataDir = path.join(home, "data");
const envPath = path.join(dataDir, "backend.env");
const deployDir = path.join(home, `app-${version}`, "deploy");
const world = process.env.FAKE_DOCKER as string;
const isReady = async () => fs.existsSync(path.join(world, "ready.json"));
const docker = (args: string[], options = {}) => runCommand("docker", args, options);

const upgrade = new Upgrade({
  dataDir,
  envPath,
  build: { version, commit: "" },
  stack: () => ({ deployDir, envPath }),
  docker,
  images: async () => !flags.includes("offline"),
  protectKeys: () => undefined,
  configure: async () => {
    upsertEnvValues(envPath, {
      FACTORY_IMAGE_TAG: `v${version}`, COMPOSE_PROJECT_DIR: deployDir, [`SINCE_${version.replaceAll(".", "_")}`]: "1", POSTGRES_PASSWORD: `for-${version}`,
    });
    return true;
  },
  start: async (stack: StackPaths) =>
    (await docker([...composeBase(stack), "up", "-d", "--no-build", "--remove-orphans"])).code === 0 && (await isReady()),
  waitReady: isReady,
  isReady,
  log: (line) => console.error(line),
  progress: () => undefined,
  freeBytes: () => (flags.includes("full") ? 1000 : Number.MAX_SAFE_INTEGER),
  installerFile: path.join(home, `app-${version}`, "installer.exe"),
  sleep: async () => undefined,
});

if (flags.includes("again")) upgrade.forgetFailure();
void upgrade.run().then((outcome) => {
  console.log(JSON.stringify({ ...outcome, installer: upgrade.previousInstaller(), state: upgrade.state() }));
});

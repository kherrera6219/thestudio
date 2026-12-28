/** Collects what the support file holds (support-file.ts writes it). */
import fs from "fs";
import os from "os";
import { app } from "electron";

import { lastCrashReport } from "./diagnostics";
import { DOCKER_QUESTION_MS, askDocker, runDocker } from "./docker";
import { composeBase } from "./factory-stack";
import { askGateway, gatewayState, readHealth } from "./gateway";
import { appBuild, secretCipher, userDataEnvPath } from "./installation";
import { appLog, consoleLog, logLine, masker } from "./logs";
import { secretValues } from "./redact";
import { readBackendEnv } from "./secrets";
import { readServiceStates } from "./service-health";
import { serviceUpgrade } from "./services";
import { makeSupportFile } from "./support-file";
import { tlsRoot } from "./tls-certs";
import { daysLeft } from "./tls-renewal";

const SUPPORT_LOG_BYTES = 1024 * 1024;

export async function supportFile() {
  const settings = readBackendEnv(userDataEnvPath(), secretCipher);
  masker.learn(secretValues(settings));
  const build = appBuild();
  const { bavail, bsize } = await fs.promises.statfs(app.getPath("userData"));
  const made = await makeSupportFile(
    {
      versions: {
        app: build.version, commit: build.commit,
        electron: process.versions.electron, chrome: process.versions.chrome, node: process.versions.node,
        system: process.platform, system_version: os.release(), processor: process.arch,
        memory_gb: os.totalmem() / 1024 ** 3, free_disk_gb: (bavail * bsize) / 1024 ** 3,
      },
      gateway: async () => (await gatewayState()).answer,
      dockerVersion: async () => (await askDocker(["version", "--format", "{{.Server.Version}}"])).output.trim(),
      services: readServiceStates,
      health: readHealth,
      backend: () => askGateway("/v1/maintenance/diagnostics", "ORCHESTRATOR_ADMIN_API_KEY", "POST"),
      settings: () => settings,
      appLog: () => appLog.tail(SUPPORT_LOG_BYTES),
      consoleLog: () => consoleLog.tail(SUPPORT_LOG_BYTES),
      serviceLogs: async () => {
        const args = [...composeBase(serviceUpgrade().stack()), "logs", "--no-color", "--tail", "500"];
        const { code, output } = await runDocker(args, { timeoutMs: DOCKER_QUESTION_MS });
        return code === 0 ? output.split(/\r?\n/).filter(Boolean) : null;
      },
      crash: lastCrashReport,
      daysOfCertificates: () => daysLeft(tlsRoot(app.getPath("userData")), Date.now()),
    },
    app.getPath("downloads"),
    { holdsSecret: (text) => masker.holdsKnown(text) },
  );
  logLine("made a support file");
  return made;
}

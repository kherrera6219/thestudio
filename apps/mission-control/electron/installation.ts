/** Where this install keeps its files, and which build it is. */
import fs from "fs";
import path from "path";
import { app, safeStorage } from "electron";

import { imageTagForVersion, parseEnvText, type StackPaths } from "./factory-stack";
import "./identity";
import { readManifest, type ImageManifest } from "./image-manifest";
import type { SecretCipher } from "./secrets";
import { makeBuild, type Build } from "./stack-version";

/** Encrypts with the Windows account (DPAPI). Elsewhere the keys stay in backend.env. */
export const secretCipher: SecretCipher = {
  isAvailable: () => process.platform === "win32" && safeStorage.isEncryptionAvailable(),
  encrypt: (text) => safeStorage.encryptString(text),
  decrypt: (data) => safeStorage.decryptString(data),
};

/** process.resourcesPath/deploy in the packaged app, or the repo's deploy/ unpackaged. */
export function resourcesDeployDir(): string {
  const packaged = path.join(process.resourcesPath, "deploy");
  if (fs.existsSync(packaged)) {
    return packaged;
  }
  return path.join(app.getAppPath(), "..", "..", "deploy");
}

export function userDataEnvPath(): string {
  return path.join(app.getPath("userData"), "backend.env");
}

/** The Compose files of this app. */
export function stackPaths(): StackPaths {
  const imagesFile = imagesOverlayPath();
  return {
    deployDir: resourcesDeployDir(), envPath: userDataEnvPath(),
    ...(fs.existsSync(imagesFile) ? { imagesFile } : {}),
  };
}

/** Names each service's image by its fingerprint. Only there in a release. */
export function imagesOverlayPath(): string {
  return path.join(app.getPath("userData"), "images.json");
}

export function freeDiskBytes(): number {
  const disk = fs.statfsSync(app.getPath("userData"));
  return disk.bavail * disk.bsize;
}

export function imageTag(): string {
  return imageTagForVersion(app.getVersion());
}

/** What scripts/build-electron.mjs wrote beside this file: the git commit, and the sha256 of
 * the list of images when this is a release. */
export function buildInfo(): { commit?: unknown; manifest?: unknown } {
  try {
    return JSON.parse(fs.readFileSync(path.join(__dirname, "build-info.json"), "utf-8")) as { commit?: unknown };
  } catch {
    return {}; // Built without it: the version alone decides.
  }
}

export function appBuild(): Build {
  return makeBuild(app.getVersion(), buildInfo().commit);
}

/** The fingerprints of this release's images, or null for an app that was built from source. */
export function releaseImages(): ImageManifest | null {
  const { manifest } = buildInfo();
  return readManifest(resourcesDeployDir(), typeof manifest === "string" ? manifest : "", appBuild());
}

/** The settings of the services, without the secrets. */
export function readEnv(): Record<string, string> {
  const envPath = userDataEnvPath();
  return fs.existsSync(envPath) ? parseEnvText(fs.readFileSync(envPath, "utf-8")) : {};
}

/**
 * The exact fingerprint (sha256 digest) of every image a release runs.
 *
 * The release workflow writes `deploy/image-manifest.json` before it builds the installer
 * (scripts/image_manifest.py), and the build puts the file's own sha256 in build-info.json.
 * An app with one runs those images and no others: a tag can be moved, a digest cannot.
 *
 * An app built on a PC from source has no manifest. Its images are matched by the version and
 * commit in their labels instead (stack-version.ts), which finds mistakes but proves nothing.
 */
import { createHash } from "crypto";
import fs from "fs";
import path from "path";

import type { Build } from "./stack-version";

export const MANIFEST_FILE = "image-manifest.json";

export type ReleaseImage = {
  /** The Compose service that runs it. */
  service: string;
  /** Registry and name, without tag or digest. */
  image: string;
  digest: string;
};
export type ImageManifest = { version: string; commit: string; images: ReleaseImage[] };

/** Written for the person. */
export class ManifestProblem extends Error {}

const damaged = (what: string) =>
  new ManifestProblem(`The app's list of services is damaged (${what}). Install theStudio again; your data stays.`);

export function parseManifest(text: string): ImageManifest {
  let value: { format?: unknown; version?: unknown; commit?: unknown; images?: unknown };
  try {
    value = JSON.parse(text) as typeof value;
  } catch {
    throw damaged("it cannot be read");
  }
  if (value?.format !== 1 || typeof value.version !== "string" || typeof value.commit !== "string") {
    throw damaged("unknown format");
  }
  if (!Array.isArray(value.images) || value.images.length === 0) throw damaged("it names no images");
  const services = new Set<string>();
  const images = value.images.map((entry: unknown) => {
    const { service, image, digest } = (entry ?? {}) as Record<string, unknown>;
    if (
      typeof service !== "string" || !/^[a-z][a-z0-9-]*$/.test(service) || services.has(service) ||
      typeof image !== "string" || !/^[a-z0-9][a-z0-9.-]*(\/[a-z0-9][a-z0-9._-]*)*$/.test(image) ||
      typeof digest !== "string" || !/^sha256:[0-9a-f]{64}$/.test(digest)
    ) {
      throw damaged(`the entry ${typeof service === "string" ? service : "without a name"}`);
    }
    services.add(service);
    return { service, image, digest };
  });
  return { version: value.version, commit: value.commit, images };
}

/**
 * The manifest of this app, or null for one built from source. `expected` is the file's sha256
 * from build-info.json, "" when the app was built without a manifest.
 */
export function readManifest(deployDir: string, expected: string, build: Build): ImageManifest | null {
  if (!expected) return null;
  let bytes: Buffer;
  try {
    bytes = fs.readFileSync(path.join(deployDir, MANIFEST_FILE));
  } catch {
    throw damaged("it is missing");
  }
  if (createHash("sha256").update(bytes).digest("hex") !== expected) throw damaged("it was changed");
  const manifest = parseManifest(bytes.toString("utf-8"));
  if (manifest.version !== build.version) throw damaged(`it is for version ${manifest.version}`);
  return manifest;
}

/** The only name under which Docker cannot hand over another image. */
export function exactRef(image: ReleaseImage): string {
  return `${image.image}@${image.digest}`;
}

/** A Compose overlay that names the image of each service. JSON is YAML too. */
export function imagesOverlay(refs: Record<string, string>): string {
  const services = Object.fromEntries(Object.entries(refs).map(([service, image]) => [service, { image }]));
  return `${JSON.stringify({ services }, null, 2)}\n`;
}

export function manifestOverlay(manifest: ImageManifest): string {
  return imagesOverlay(Object.fromEntries(manifest.images.map((image) => [image.service, exactRef(image)])));
}

/** The studio's own images, to remove with everything else. Never fails: there may be no manifest. */
export function ownRefs(deployDir: string): string[] {
  try {
    return parseManifest(fs.readFileSync(path.join(deployDir, MANIFEST_FILE), "utf-8"))
      .images.filter((image) => image.image.includes("/thestudio-"))
      .map(exactRef);
  } catch {
    return [];
  }
}

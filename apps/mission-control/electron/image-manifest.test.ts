import { createHash } from "crypto";
import fs from "fs";
import os from "os";
import path from "path";

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { MANIFEST_FILE, manifestOverlay, ownRefs, parseManifest, readManifest } from "./image-manifest";
import { makeBuild } from "./stack-version";

const DIGEST = `sha256:${"a".repeat(64)}`;
const entry = { service: "dashboard", image: "ghcr.io/kherrera6219/thestudio-dashboard", digest: DIGEST };
const manifest = { format: 1, version: "2.5.0", commit: "abc", images: [entry, { service: "redis", image: "redis", digest: DIGEST }] };
const build = makeBuild("2.5.0", "abc");
const sha = (text: string) => createHash("sha256").update(text).digest("hex");
let folder: string;

beforeEach(() => { folder = fs.mkdtempSync(path.join(os.tmpdir(), "manifest-")); });
afterEach(() => fs.rmSync(folder, { recursive: true, force: true }));

const write = (text: string) => { fs.writeFileSync(path.join(folder, MANIFEST_FILE), text); return sha(text); };

describe("the list of a release's images", () => {
  it("names every image by its fingerprint", () => {
    const read = readManifest(folder, write(JSON.stringify(manifest)), build)!;
    expect(JSON.parse(manifestOverlay(read))).toEqual({ services: {
      dashboard: { image: `ghcr.io/kherrera6219/thestudio-dashboard@${DIGEST}` },
      redis: { image: `redis@${DIGEST}` },
    } });
    expect(ownRefs(folder)).toEqual([`ghcr.io/kherrera6219/thestudio-dashboard@${DIGEST}`]);
  });

  it("is not needed by an app built from source, even when a file lies there", () => {
    write(JSON.stringify(manifest));
    expect(readManifest(folder, "", build)).toBeNull();
  });

  it("is refused when it is missing, changed or for another version", () => {
    expect(() => readManifest(folder, sha("x"), build)).toThrow(/missing.*Install theStudio again/);
    const expected = write(JSON.stringify(manifest));
    expect(() => readManifest(folder, expected, makeBuild("2.6.0", "abc"))).toThrow(/for version 2\.5\.0/);
    write(JSON.stringify(manifest).replaceAll("aaaa", "bbbb"));
    expect(() => readManifest(folder, expected, build)).toThrow(/changed/);
  });

  it.each([
    ["a tag in place of a digest", { ...entry, digest: "latest" }],
    ["a tag in the name", { ...entry, image: "redis:8" }],
    ["an option as a name", { ...entry, image: "--privileged" }],
    ["a service twice", manifest.images[1]],
  ])("refuses %s", (_case, wrong) => {
    expect(() => parseManifest(JSON.stringify({ ...manifest, images: [manifest.images[1], wrong] }))).toThrow(/damaged/);
  });
});

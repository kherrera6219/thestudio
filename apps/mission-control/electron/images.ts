/** Brings the studio's images to this PC. */
import fs from "fs";

import {
  formatBytes,
  formatThroughput,
  imagesToPull,
  localImageCandidates,
  parsePullProgress,
  unusedServices,
} from "./factory-stack";
import { askDocker, runDocker } from "./docker";
import { ManifestProblem, exactRef, manifestOverlay, type ImageManifest } from "./image-manifest";
import { appBuild, imageTag, imagesOverlayPath, readEnv, releaseImages } from "./installation";
import { logLine } from "./logs";
import type { RunResult } from "./run-command";
import {
  IMAGE_INSPECT_FORMAT,
  LOCAL_IMAGES_SWITCH,
  chooseImage,
  describeBuild,
  localImagesForced,
  parseImage,
  type LocalImage,
} from "./stack-version";
import { report, stepReport } from "./status-window";

/** The images on this PC that could be `image`: the release's own name first. */
async function localImages(image: string, tag: string): Promise<LocalImage[]> {
  const found: LocalImage[] = [];
  for (const ref of [image, ...localImageCandidates(image, tag)]) {
    const answer = await askDocker(["image", "inspect", "--format", IMAGE_INSPECT_FORMAT, ref]);
    if (answer.code === 0) found.push(parseImage(ref, answer.output));
  }
  return found;
}

/** Downloads an image, showing how fast it goes. */
async function pullImage(image: string, imgProgressText: string, fraction: number): Promise<RunResult> {
  stepReport("images", `Downloading ${imgProgressText}…`, fraction, `pulling ${image}`);
  const downloadStartTime = Date.now();
  let lastBytes = 0;
  let lastTime = downloadStartTime;

  return runDocker(["pull", image], { onLine: (line) => {
    // Parse layer progress for real-time throughput
    const progress = parsePullProgress(line);
    if (progress && progress.totalBytes > 0) {
      const now = Date.now();
      const deltaSec = (now - lastTime) / 1000;
      if (deltaSec >= 0.5) {
        const deltaBytes = Math.max(0, progress.currentBytes - lastBytes);
        const bytesPerSec = deltaSec > 0 ? deltaBytes / deltaSec : 0;
        const currentThroughput = formatThroughput(bytesPerSec);
        const bytesProgress = `${formatBytes(progress.currentBytes)} / ${formatBytes(progress.totalBytes)}`;
        lastBytes = progress.currentBytes;
        lastTime = now;
        report({
          step: "images",
          imageProgress: `${imgProgressText} (${Math.round((progress.currentBytes / progress.totalBytes) * 100)}%)`,
          throughput: currentThroughput,
          bytesProgress,
        });
      }
    }

    // Docker's per-layer progress is noisy; keep only milestone lines in the log view.
    if (/Pull complete|Downloaded newer|Status:|digest:|error/i.test(line)) {
      report({ log: line });
    }
  } });
}

/**
 * The images of a release, by fingerprint. An image on the PC with the right name but another
 * content does not have it, so the right one is downloaded beside it.
 */
async function ensureExactImages(manifest: ImageManifest): Promise<boolean> {
  const has = async (ref: string) => (await askDocker(["image", "inspect", "--format", "{{.Id}}", ref])).code === 0;
  const unused = unusedServices(readEnv());
  const images = manifest.images.filter(({ service }) => !unused.includes(service));
  for (const [index, image] of images.entries()) {
    const ref = exactRef(image);
    const fraction = index / images.length;
    const text = `Image ${index + 1} of ${images.length}`;
    if (await has(ref)) {
      stepReport("images", `${text} already present.`, fraction, `present: ${ref}`);
      continue;
    }
    const pulled = await pullImage(ref, text, fraction);
    if (pulled.code !== 0 || !(await has(ref))) {
      report({ step: "images", failed: true, detail: `Could not download ${image.image}.`,
        log: pulled.output.trim().split("\n").slice(-3).join(" | ") });
      return false;
    }
  }
  const overlay = imagesOverlayPath();
  fs.writeFileSync(`${overlay}.partial`, manifestOverlay(manifest));
  fs.renameSync(`${overlay}.partial`, overlay);
  stepReport("images", `All ${images.length} images ready.`, 1,
    `all ${images.length} images have the fingerprints of release ${manifest.version}`);
  return true;
}

/**
 * Makes sure every studio image of this build is present, downloading what is missing.
 * An image from another build never stands in for this one, whatever its name.
 * A release goes by fingerprint; an app built from source by what the images say they are.
 */
export async function ensureImages(): Promise<boolean> {
  const tag = imageTag();
  const images = imagesToPull(tag, unusedServices(readEnv()));
  const build = appBuild();
  const localOnly = localImagesForced(process.env);
  if (!localOnly) {
    try {
      const manifest = releaseImages();
      if (manifest) return await ensureExactImages(manifest);
      logLine("this app was built from source: images are matched by version and commit, not by fingerprint");
    } catch (error) {
      if (!(error instanceof ManifestProblem)) throw error;
      report({ step: "images", failed: true, detail: error.message, log: error.message });
      return false;
    }
  }
  fs.rmSync(imagesOverlayPath(), { force: true });
  if (localOnly) logLine(`${LOCAL_IMAGES_SWITCH} is set: local images are used whatever build they are`);
  for (const [index, image] of images.entries()) {
    const fraction = index / images.length;
    const imgProgressText = `Image ${index + 1} of ${images.length}`;

    // 1. Use an image on this PC that belongs to this build
    const found = await localImages(image, tag);
    const chosen = chooseImage(found, image, build, localOnly);
    if (chosen) {
      if (chosen.ref !== image) {
        const tagged = await askDocker(["tag", chosen.ref, image]);
        if (tagged.code !== 0) {
          report({ step: "images", failed: true, detail: `Could not use the local image ${chosen.ref}.`,
            log: tagged.output.trim() });
          return false;
        }
      }
      stepReport("images", `${imgProgressText} already present.`, fraction,
        `present: ${chosen.ref} ${describeBuild(chosen.build)}`);
      continue;
    }
    for (const other of found) {
      logLine(`not used: ${other.ref} is ${describeBuild(other.build)}, the app is ${describeBuild(build)}`);
    }

    // 2. Download it
    const pulled = await pullImage(image, imgProgressText, fraction);
    if (pulled.code !== 0) {
      const detail = found.length
        ? "The studio images on this PC are from another build and the right ones could not be downloaded. " +
          "If you build them yourself, run: python scripts/preload_desktop_images.py --build"
        : `Could not download ${image}.`;
      report({ step: "images", failed: true, detail,
        log: pulled.output.trim().split("\n").slice(-3).join(" | ") });
      return false;
    }
  }

  stepReport("images", `All ${images.length} images ready.`, 1);
  return true;
}

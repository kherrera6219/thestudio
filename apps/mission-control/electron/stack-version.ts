/**
 * Decides whether running services and Docker images belong to this build of the app.
 *
 * Every image carries its version and git commit (labels, set by the Dockerfiles), and the
 * gateway's /readyz answers with the same two. Nothing here touches Docker or Electron.
 */

export type Build = {
  version: string;
  /** Git commit, or "" when it is not known. */
  commit: string;
};

export const VERSION_LABEL = "org.opencontainers.image.version";
export const COMMIT_LABEL = "org.opencontainers.image.revision";

/** `docker image inspect --format`: creation time, a space, the labels as JSON. */
export const IMAGE_INSPECT_FORMAT = "{{.Created}} {{json .Config.Labels}}";

/** Set to 1 to run local images whatever their labels say. For developers. */
export const LOCAL_IMAGES_SWITCH = "STUDIO_USE_LOCAL_IMAGES";

export function localImagesForced(env: Record<string, string | undefined>): boolean {
  return /^(1|true|yes|on)$/i.test(env[LOCAL_IMAGES_SWITCH]?.trim() ?? "");
}

/** "" for anything that is not a commit, such as "unknown". */
function commitOf(value: unknown): string {
  const text = typeof value === "string" ? value.trim().toLowerCase() : "";
  return /^[0-9a-f]{7,64}$/.test(text) ? text : "";
}

function versionOf(value: unknown): string {
  const text = typeof value === "string" ? value.trim().replace(/^v/i, "") : "";
  return text === "unknown" ? "" : text;
}

export function makeBuild(version: unknown, commit: unknown): Build {
  return { version: versionOf(version), commit: commitOf(commit) };
}

function record(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null ? (value as Record<string, unknown>) : {};
}

/** What the gateway says it is. Services from before 2.4.0 don't say: version "". */
export function gatewayBuild(answer: unknown): Build {
  const { version, build } = record(answer);
  return makeBuild(version, build);
}

export function describeBuild(build: Build): string {
  const version = build.version || "no version";
  return build.commit ? `${version} (${build.commit.slice(0, 12)})` : version;
}

export type Match = "same" | "same-version" | "different";

/**
 * "same-version" means one side does not know its commit, so a difference would not show.
 * Only two known commits can tell two builds of one version apart.
 */
export function compareBuilds(app: Build, other: Build): Match {
  if (!app.version || app.version !== other.version) return "different";
  if (!app.commit || !other.commit) return "same-version";
  const [short, long] = [app.commit, other.commit].sort((a, b) => a.length - b.length);
  return long.startsWith(short) ? "same" : "different";
}

export function shouldReplaceStack(app: Build, running: Build): boolean {
  return compareBuilds(app, running) === "different";
}

export type LocalImage = {
  ref: string;
  build: Build;
  /** Milliseconds since 1970; 0 when unknown. */
  created: number;
};

/** Reads the answer to IMAGE_INSPECT_FORMAT. */
export function parseImage(ref: string, output: string): LocalImage {
  const line = output.trim();
  const space = line.indexOf(" ");
  let labels: Record<string, unknown> = {};
  try {
    labels = record(JSON.parse(line.slice(space + 1)));
  } catch {
    // No readable labels: the image counts as one that does not say what it is.
  }
  return {
    ref,
    build: makeBuild(labels[VERSION_LABEL], labels[COMMIT_LABEL]),
    created: Date.parse(line.slice(0, Math.max(0, space))) || 0,
  };
}

/**
 * The image on this PC to run, or null to download the release.
 *
 * `images` holds the release's own name first, then the local names. An image must carry
 * the app's version, and its commit when both are known. A proven commit beats an unknown
 * one, then the newest wins, so a rebuild replaces the copy that was tagged before it.
 * With the developer switch the first local name wins, labels or not.
 */
export function chooseImage(
  images: LocalImage[],
  published: string,
  app: Build,
  localOnly: boolean,
): LocalImage | null {
  if (localOnly) return images.find((image) => image.ref !== published) ?? images[0] ?? null;
  const proven = (image: LocalImage) => (compareBuilds(app, image.build) === "same" ? 1 : 0);
  const usable = images.filter((image) => compareBuilds(app, image.build) !== "different");
  usable.sort((a, b) => proven(b) - proven(a) || b.created - a.created);
  return usable[0] ?? null;
}

export type StudioWork = "idle" | "busy" | "unknown";

/** Reads /v1/operations/agents: is any role working on a production right now? */
export function studioWork(answer: unknown): StudioWork {
  const { agents, runtime, runtime_error: failed } = record(answer);
  if (!Array.isArray(agents) || agents.length === 0) return "unknown";
  const working = agents.some((agent) => {
    const ids = record(agent).active_production_ids;
    return Array.isArray(ids) && ids.length > 0;
  });
  if (working) return "busy";
  return failed || record(runtime).db_ready !== true ? "unknown" : "idle";
}

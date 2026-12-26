/**
 * The installed factory's Docker stack, described without Electron.
 *
 * Everything the desktop app and the uninstaller need to agree on lives here:
 * the compose project name, which files and env to use, which images to pull,
 * and the exact argv for each lifecycle action. It imports nothing from
 * `electron`, so the uninstaller runs it under plain Node
 * (`ELECTRON_RUN_AS_NODE=1`, see maintenance.ts) and Vitest can test it.
 */

import path from "path";

/**
 * Compose project for the INSTALLED app. Deliberately not "deploy": compose
 * derives a default project name from the compose file's directory, which is
 * `deploy/` in both a developer checkout and the packaged resources. Sharing it
 * would let the installed app's uninstaller (`down -v`) delete a developer's
 * own stack and data.
 */
export const COMPOSE_PROJECT = "thestudio-app";

/** Registry the release workflow publishes to (see .github/workflows/release.yml). */
export const DEFAULT_IMAGE_REGISTRY = "ghcr.io/kherrera6219";

/** Studio images published per release (see .github/workflows/release.yml). */
export const SERVICE_IMAGES = [
  "orchestrator",
  "api-gateway",
  "protocol-bus-mcp",
  "dashboard",
  "render-worker",
  "mission-control",
] as const;

/** Services that only run when COMPOSE_PROFILES names their profile, and that profile. */
export const OPTIONAL_SERVICES: Record<string, string> = { jaeger: "tracing", dashboard: "dashboard" };

/** The optional services that these settings (backend.env) do not ask for. */
export function unusedServices(backend: Record<string, string>): string[] {
  const asked = (backend.COMPOSE_PROFILES ?? "").split(",").map((name) => name.trim());
  return Object.entries(OPTIONAL_SERVICES)
    .filter(([, profile]) => !asked.includes(profile) && !asked.includes("*"))
    .map(([service]) => service);
}

export type StackPaths = {
  /** Directory holding docker-compose.yaml and docker-compose.installer.yaml. */
  deployDir: string;
  /** The generated backend .env. */
  envPath: string;
  /** Names the exact image of each service (image-manifest.ts, upgrade.ts); else the tag decides. */
  imagesFile?: string;
};

/** Release tag the images were published under: "v" + the app version. */
export function imageTagForVersion(appVersion: string): string {
  const version = appVersion.trim().replace(/^v/i, "");
  if (!/^\d+\.\d+\.\d+([-.+][0-9A-Za-z.-]+)?$/.test(version)) {
    throw new Error(`Not a release version: ${appVersion}`);
  }
  return `v${version}`;
}

export function publishedImage(name: string, tag: string, registry = DEFAULT_IMAGE_REGISTRY): string {
  return `${registry.replace(/\/+$/, "")}/thestudio-${name}:${tag}`;
}

/** Every image a first run pulls, in the order the progress window shows. */
export function imagesToPull(tag: string, unused: string[] = [], registry = DEFAULT_IMAGE_REGISTRY): string[] {
  return SERVICE_IMAGES.filter((name) => !unused.includes(name)).map((name) => publishedImage(name, tag, registry));
}

/**
 * Local names to look for before downloading an image. One that belongs to the app's
 * own build (chooseImage in stack-version.ts) is tagged with the published name, which
 * saves the multi-gigabyte pull.
 */
export function localImageCandidates(image: string, tag: string): string[] {
  const candidates: string[] = [];
  // Service image matching
  for (const svc of SERVICE_IMAGES) {
    if (image.includes(`thestudio-${svc}`)) {
      candidates.push(`thestudio-${svc}:${tag}`);
      candidates.push(`thestudio-${svc}:latest`);
      candidates.push(`thestudio-app-${svc}:latest`);
      // Never theFactory's names: on a machine with both products, retagging
      // thefactory/orchestrator would run theFactory's code as theStudio's.
    }
  }

  return Array.from(new Set(candidates)).filter((c) => c !== image);
}

/** Parses byte strings like '12.4MB', '500KB', '1.2GB', '45B' into raw bytes. */
export function parseByteUnit(val: string): number {
  const match = val.trim().match(/^([\d.]+)\s*([a-zA-Z]+)$/);
  if (!match) return 0;
  const num = parseFloat(match[1]);
  const unit = match[2].toUpperCase();
  switch (unit) {
    case "B": return Math.round(num);
    case "KB": case "KIB": return Math.round(num * 1024);
    case "MB": case "MIB": return Math.round(num * 1024 * 1024);
    case "GB": case "GIB": return Math.round(num * 1024 * 1024 * 1024);
    default: return Math.round(num);
  }
}

/**
 * Parses Docker pull progress lines such as:
 * "e387034c44c5: Downloading [=====> ] 12.3MB/114.2MB"
 * or "Extracting [========> ] 45.6MB/114.2MB"
 */
export function parsePullProgress(line: string): {
  layerId?: string;
  currentBytes: number;
  totalBytes: number;
  phase: string;
} | null {
  const layerMatch = line.match(/^([a-f0-9]+):\s*(Downloading|Extracting)\s+\[[=>\s]+\]\s+([\d.]+\s*[a-zA-Z]+)\/([\d.]+\s*[a-zA-Z]+)/i);
  if (layerMatch) {
    return {
      layerId: layerMatch[1],
      phase: layerMatch[2].toLowerCase(),
      currentBytes: parseByteUnit(layerMatch[3]),
      totalBytes: parseByteUnit(layerMatch[4]),
    };
  }
  return null;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function formatThroughput(bytesPerSec: number): string {
  if (bytesPerSec <= 0) return "0.0 MB/s";
  return `${formatBytes(bytesPerSec)}/s`;
}

/** Before an update the images that ran get this tag, so that going back needs no download. */
export const KEPT_TAG = "before-update";

export function keptImage(name: string): string {
  return `thestudio-${name}:${KEPT_TAG}`;
}

/** Leading `docker compose ...` arguments shared by every action. */
export function composeBase(paths: StackPaths): string[] {
  return [
    "compose",
    "--project-name", COMPOSE_PROJECT,
    "--env-file", paths.envPath,
    "--project-directory", paths.deployDir,
    "-f", path.join(paths.deployDir, "docker-compose.yaml"),
    "-f", path.join(paths.deployDir, "docker-compose.installer.yaml"),
    ...(paths.imagesFile ? ["-f", paths.imagesFile] : []),
  ];
}

/** Compose leaves out what a profile switches off, also when it stops or removes. This names all. */
const EVERY_PROFILE = Object.values(OPTIONAL_SERVICES).flatMap((profile) => ["--profile", profile]);

/**
 * Removes the containers of optional services that nobody asked for: an earlier version
 * always ran them, and `up --remove-orphans` does not see them. Their images stay.
 */
export function removeUnused(paths: StackPaths, unused: string[]): string[][] {
  return unused.length ? [[...composeBase(paths), ...EVERY_PROFILE, "rm", "--stop", "--force", ...unused]] : [];
}

export type StackAction = "up" | "stop" | "down" | "purge";

/**
 * Argv lists (each run as `docker <argv>`) for a lifecycle action.
 *
 * - up    start containers; never builds (--no-build), pulls are done first,
 *         one image at a time, so the progress window can count them.
 * - stop  stop containers, keep them and all data.
 * - down  remove containers and the network; KEEP volumes (the default
 *         uninstall: missions, vault and audit evidence survive a reinstall).
 * - purge remove containers, volumes, and the factory's own images.
 */
export function stackCommands(
  action: StackAction,
  paths: StackPaths,
  tag: string,
  /** The images of a release, by digest: they have no tag to remove them by. */
  exactImages: string[] = [],
): string[][] {
  const base = composeBase(paths);
  switch (action) {
    case "up":
      return [[...base, "up", "-d", "--no-build", "--remove-orphans"]];
    case "stop":
      return [[...base, ...EVERY_PROFILE, "stop"]];
    case "down":
      return [[...base, ...EVERY_PROFILE, "down", "--remove-orphans"]];
    case "purge":
      return [
        [...base, ...EVERY_PROFILE, "down", "--volumes", "--remove-orphans"],
        ...[...imagesToPull(tag), ...exactImages, ...SERVICE_IMAGES.map(keptImage)]
          .map((image) => ["image", "rm", "--force", image]),
      ];
    default: {
      const unreachable: never = action;
      throw new Error(`Unknown stack action: ${String(unreachable)}`);
    }
  }
}

/** Steps shown in the first-run / startup progress window, in order. */
export const STARTUP_STEPS = [
  { id: "docker", label: "Check Docker Desktop" },
  { id: "configure", label: "Prepare configuration" },
  { id: "images", label: "Download studio images" },
  { id: "start", label: "Start services" },
  { id: "health", label: "Wait for services to report healthy" },
] as const;

export type StartupStepId = (typeof STARTUP_STEPS)[number]["id"];

/**
 * Overall 0-100 progress. Image downloads dominate a first run, so they get
 * the widest band; every other step is a fixed slice.
 */
export function overallProgress(step: StartupStepId, fraction = 0): number {
  const bands: Record<StartupStepId, [number, number]> = {
    docker: [0, 5],
    configure: [5, 10],
    images: [10, 80],
    start: [80, 90],
    health: [90, 100],
  };
  const [start, end] = bands[step];
  const bounded = Math.min(1, Math.max(0, fraction));
  return Math.round(start + (end - start) * bounded);
}

/** "recovering": the services run, but the database or Redis does not answer right now. */
export type FactoryHealth = "running" | "starting" | "recovering" | "stopped" | "unreachable";

/** Tray wording for a health state. */
export function healthLabel(health: FactoryHealth): string {
  switch (health) {
    case "running":
      return "Studio running";
    case "starting":
      return "Studio starting…";
    case "recovering":
      return "Studio reconnecting…";
    case "stopped":
      return "Studio stopped";
    default:
      return "Studio not reachable";
  }
}

/**
 * The standalone server must run from a real directory. Inside the packaged
 * app, `app.getAppPath()` is `resources\app.asar` -- an archive file -- and a
 * child process cannot use a path inside it as its working directory: spawn
 * fails with ENOENT naming the executable, which is what crashed the first
 * installed build (2026-09-27). package.json build.asarUnpack extracts the
 * server to `resources\app.asar.unpacked`; prefer that.
 */
export function standaloneServerCandidates(appPath: string, cwd: string): string[] {
  const unpacked = appPath.replace(/app\.asar$/, "app.asar.unpacked");
  return [
    path.join(unpacked, ".next", "standalone", "server.js"),
    path.join(appPath, ".next", "standalone", "server.js"),
    path.join(cwd, ".next", "standalone", "server.js"),
  ];
}

/** Parses KEY=value lines (no expansion; comments and blanks ignored). */
export function parseEnvText(text: string): Record<string, string> {
  const values: Record<string, string> = {};
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    const eq = line.indexOf("=");
    if (eq <= 0) continue;
    values[line.slice(0, eq).trim()] = line.slice(eq + 1).trim().replace(/^"(.*)"$/, "$1");
  }
  return values;
}

/** Secrets the Mission Control container receives, mirrored for the embedded server. */
export const EMBEDDED_SERVER_SECRETS = [
  "INTERNAL_SERVICE_API_KEY",
  "ORCHESTRATOR_ADMIN_API_KEY",
  "MISSION_CONTROL_ADMIN_KEY",
  "MISSION_CONTROL_SESSION_SECRET",
  "VAULT_ADMIN_KEY",
] as const;

export function gatewayBaseUrl(backend: Record<string, string>): string {
  return `http://localhost:${backend.API_GATEWAY_HOST_PORT || "8200"}`;
}

/**
 * Environment for the desktop app's embedded Next.js server, equivalent to the
 * mission-control container's (deploy/docker-compose.yaml) but addressed from
 * the host: services by their published localhost ports, and the vault file in
 * the app's own data folder rather than %USERPROFILE%\.thefactory, which a
 * developer's Mission Control may also use. Without this the embedded server
 * held no key, so every gateway call was refused and the home page reported
 * "Mission metrics are unavailable" on a working install.
 */
export function embeddedServerEnv(
  backend: Record<string, string>,
  vaultDataPath: string,
  desktopToken?: string,
): Record<string, string> {
  const trimmedToken = desktopToken?.trim() ?? "";
  const env: Record<string, string> = {
    MISSION_API_BASE_URL: gatewayBaseUrl(backend),
    NEXT_PUBLIC_API_BASE_URL: gatewayBaseUrl(backend),
    ...(trimmedToken
      ? { MISSION_CONTROL_DESKTOP_TOKEN: trimmedToken }
      : {
          // Fallback for standalone invocations/tests without a desktop launch secret.
          OPERATOR_SESSION_BYPASS: "true",
        }),
    MISSION_CONTROL_SESSION_SECURE: "false",
    VAULT_DATA_PATH: vaultDataPath,
    ENVIRONMENT: backend.ENVIRONMENT || "desktop",
    STUDIO_STRICT_SETTINGS: backend.STUDIO_STRICT_SETTINGS || "",
    STUDIO_MAX_REQUEST_BYTES: backend.STUDIO_MAX_REQUEST_BYTES || "",
  };
  // Same host folder the orchestrator delivers into (see configureBackend).
  if (backend.MISSION_OUTPUT_HOST_ROOT) env.MISSION_OUTPUT_ROOT = backend.MISSION_OUTPUT_HOST_ROOT;
  for (const key of EMBEDDED_SERVER_SECRETS) {
    if (backend[key]) env[key] = backend[key];
  }
  return env;
}

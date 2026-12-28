import fs from "fs";
import path from "path";
import { describe, expect, it } from "vitest";
import {
  COMPOSE_PROJECT,
  OPTIONAL_SERVICES,
  keptImage,
  imageTagForVersion,
  imagesToPull,
  overallProgress,
  removeUnused,
  stackCommands,
  unusedServices,
  standaloneServerCandidates,
  embeddedServerEnv,
  parseEnvText,
  localImageCandidates,
  parsePullProgress,
  parseByteUnit,
  formatBytes,
  formatThroughput,
} from "./factory-stack";
import { describe as describeStep, parseArgs, runMaintenance } from "./maintenance";

const PATHS = { deployDir: path.join("C:", "app", "resources", "deploy"), envPath: "C:/data/backend.env" };

describe("factory stack", () => {
  it("never shares a compose project with a developer checkout", () => {
    // `deploy` is what compose infers from the deploy/ directory in BOTH layouts.
    expect(COMPOSE_PROJECT).not.toBe("deploy");
    for (const action of ["up", "stop", "down", "purge"] as const) {
      for (const argv of stackCommands(action, PATHS, "v1.2.3")) {
        if (argv[0] === "compose") {
          expect(argv.slice(0, 3)).toEqual(["compose", "--project-name", COMPOSE_PROJECT]);
        }
      }
    }
  });

  it("starts without building and pulls every published image", () => {
    const [up] = stackCommands("up", PATHS, "v1.2.3");
    expect(up).toContain("--no-build");
    const images = imagesToPull("v1.2.3");
    expect(images).toContain("ghcr.io/kherrera6219/thestudio-orchestrator:v1.2.3");
    expect(images).toContain("ghcr.io/kherrera6219/thestudio-render-worker:v1.2.3");
    expect(images.some((image) => image.includes("sandbox"))).toBe(false);
    expect(images.every((image) => image.endsWith(":v1.2.3"))).toBe(true);
  });

  it("keeps data volumes unless purging", () => {
    const [down] = stackCommands("down", PATHS, "v1.2.3");
    expect(down).not.toContain("--volumes");
    const [purgeDown, ...removals] = stackCommands("purge", PATHS, "v1.2.3");
    expect(purgeDown).toContain("--volumes");
    expect(removals.every((argv) => argv[0] === "image" && argv[1] === "rm")).toBe(true);
    expect(removals.map((argv) => argv[argv.length - 1])).toContain(
      "ghcr.io/kherrera6219/thestudio-render-worker:v1.2.3",
    );
  });

  it("purges a release's images by fingerprint, and those kept from before an update", () => {
    const own = "ghcr.io/kherrera6219/thestudio-dashboard";
    const removed = stackCommands("purge", PATHS, "v1.2.3", [`${own}@sha256:1`]).flat();
    expect(removed).toContain(`${own}@sha256:1`);
    expect(removed).toContain(keptImage("dashboard"));
  });

  it("leaves the optional services out until the settings ask for them", () => {
    expect(unusedServices({})).toEqual(["jaeger", "dashboard"]);
    expect(unusedServices({ COMPOSE_PROFILES: " dashboard, x" })).toEqual(["jaeger"]);
    expect(unusedServices({ COMPOSE_PROFILES: "tracing,dashboard" })).toEqual([]);
    const without = imagesToPull("v1.2.3", unusedServices({}));
    expect(without).toHaveLength(imagesToPull("v1.2.3").length - 1);
    expect(without.join()).not.toContain("dashboard");
  });

  it("agrees with the Compose file about which services are optional", () => {
    const compose = fs.readFileSync(path.join(import.meta.dirname, "../../../deploy/docker-compose.yaml"), "utf-8").replaceAll("\r\n", "\n");
    const found = [...compose.matchAll(/^ {2}([a-z-]+):\n {4}profiles: \["([a-z-]+)"\]$/gm)];
    expect(Object.fromEntries(found.map(([, service, profile]) => [service, profile]))).toEqual(OPTIONAL_SERVICES);
  });

  it("removes what an earlier version left running, and nothing that is asked for", () => {
    expect(removeUnused(PATHS, [])).toEqual([]);
    const [argv] = removeUnused(PATHS, ["jaeger"]);
    // Compose only finds a service whose profile is on.
    expect(argv.join(" ")).toContain("--profile tracing");
    expect(argv.slice(-4)).toEqual(["rm", "--stop", "--force", "jaeger"]);
    for (const action of ["stop", "down", "purge"] as const) {
      expect(stackCommands(action, PATHS, "v1.2.3")[0].join(" ")).toContain("--profile tracing --profile dashboard");
    }
    expect(stackCommands("up", PATHS, "v1.2.3")[0]).not.toContain("--profile");
  });

  it("derives the image tag from the app version, and refuses anything else", () => {
    expect(imageTagForVersion("1.4.0")).toBe("v1.4.0");
    expect(imageTagForVersion("v1.4.0-rc.1")).toBe("v1.4.0-rc.1");
    expect(() => imageTagForVersion("latest")).toThrow();
  });

  it("maps startup steps to a monotonic 0-100 progress", () => {
    const points = [
      overallProgress("docker"),
      overallProgress("images", 0),
      overallProgress("images", 0.5),
      overallProgress("images", 1),
      overallProgress("health", 1),
    ];
    expect(points).toEqual([...points].sort((a, b) => a - b));
    expect(points[points.length - 1]).toBe(100);
    expect(overallProgress("images", 7)).toBe(80);
  });
});

describe("uninstall maintenance", () => {
  const args = ["down", "--deploy-dir", PATHS.deployDir, "--env", PATHS.envPath, "--version", "1.2.3"];

  it("parses the NSIS command line", () => {
    expect(parseArgs(args)).toEqual({
      action: "down",
      deployDir: PATHS.deployDir,
      envPath: PATHS.envPath,
      version: "1.2.3",
    });
    expect(() => parseArgs(["up", ...args.slice(1)])).toThrow(/stop, down or purge/);
    expect(() => parseArgs(["down", "--env"])).toThrow();
  });

  it("does nothing and succeeds when Docker is absent", () => {
    const log: string[] = [];
    const ran: string[][] = [];
    const code = runMaintenance(parseArgs(args), (l) => log.push(l), (argv) => {
      ran.push(argv);
      return { status: null, output: "" };
    });
    expect(code).toBe(0);
    expect(ran).toHaveLength(1); // only the probe
    expect(log.join("\n")).toMatch(/no theStudio stack/);
  });

  it("warns that purge could not remove data when Docker is absent", () => {
    const log: string[] = [];
    runMaintenance(parseArgs(["purge", ...args.slice(1)]), (l) => log.push(l), () => ({
      status: 1,
      output: "",
    }));
    expect(log.join("\n")).toMatch(/could not be removed/);
  });

  it("reports each step and treats an already-removed image as done", () => {
    const log: string[] = [];
    const code = runMaintenance(
      parseArgs(["purge", ...args.slice(1)]),
      (l) => log.push(l),
      (argv) => (argv[0] === "image"
        ? { status: 1, output: "Error: No such image: x" }
        : { status: 0, output: "" }),
      () => true,
    );
    expect(code).toBe(0);
    expect(log.some((l) => /ALL theStudio data volumes/.test(l))).toBe(true);
    expect(log[log.length - 1]).toBe("Finished.");
  });

  it("exits 3 when a step fails, naming it", () => {
    const log: string[] = [];
    const code = runMaintenance(parseArgs(args), (l) => log.push(l),
      (argv) => (argv[0] === "version" ? { status: 0, output: "29.0" } : { status: 1, output: "boom" }),
      () => true);
    expect(code).toBe(3);
    expect(log.join("\n")).toMatch(/FAILED \(boom\)/);
  });

  it("skips cleanly when the app was never started", () => {
    const log: string[] = [];
    const code = runMaintenance(parseArgs(args), (l) => log.push(l),
      () => ({ status: 0, output: "" }), () => false);
    expect(code).toBe(0);
    expect(log.join("\n")).toMatch(/never started/);
  });

  it("describes steps in operator language", () => {
    expect(describeStep(["compose", "stop"])).toMatch(/Stopping/);
    expect(describeStep(["image", "rm", "--force", "x:1"])).toBe("Removing image x:1");
  });
});

describe("packaged server location", () => {
  it("prefers the unpacked server over a path inside app.asar", () => {
    // A child process cannot use a directory inside app.asar as its cwd:
    // that crashed the first installed build with "spawn ... ENOENT".
    const appPath = path.join("C:", "Program Files", "theFactory", "resources", "app.asar");
    const [first, second] = standaloneServerCandidates(appPath, "C:/cwd");
    expect(first).toBe(path.join("C:", "Program Files", "theFactory", "resources",
      "app.asar.unpacked", ".next", "standalone", "server.js"));
    expect(second).toContain(path.join("app.asar", ".next"));
  });

  it("uses the app directory itself when unpackaged", () => {
    const [first] = standaloneServerCandidates("C:/repo/apps/mission-control", "C:/cwd");
    expect(first).toBe(path.join("C:/repo/apps/mission-control", ".next", "standalone", "server.js"));
  });
});

describe("embedded server environment", () => {
  const backend = parseEnvText([
    "# comment",
    "INTERNAL_SERVICE_API_KEY=aaa",
    "MISSION_CONTROL_ADMIN_KEY=bbb",
    'MISSION_CONTROL_SESSION_SECRET="ccc"',
    "API_GATEWAY_HOST_PORT=8200",
    "POSTGRES_PASSWORD=never-forwarded",
  ].join("\r\n"));

  it("parses env files, quotes and CRLF included", () => {
    expect(backend.MISSION_CONTROL_SESSION_SECRET).toBe("ccc");
    expect(backend.API_GATEWAY_HOST_PORT).toBe("8200");
  });

  it("gives the embedded server the container's keys and host-side URLs", () => {
    const env = embeddedServerEnv(
      { ...backend, ORCHESTRATOR_ADMIN_API_KEY: "admin-key-999" },
      "C:/data/vault/vault.json",
    );
    expect(env.INTERNAL_SERVICE_API_KEY).toBe("aaa");
    expect(env.ORCHESTRATOR_ADMIN_API_KEY).toBe("admin-key-999");
    expect(env.MISSION_CONTROL_ADMIN_KEY).toBe("bbb");
    expect(env.MISSION_API_BASE_URL).toBe("http://localhost:8200");
    // The installed app does not open the orchestrator's port, so nothing may point at it.
    expect(JSON.stringify(env)).not.toContain("8201");
    expect(env.VAULT_DATA_PATH).toBe("C:/data/vault/vault.json");
  });

  it("points the output-folder routes at the folder the orchestrator delivers into", () => {
    const env = embeddedServerEnv({ ...backend, MISSION_OUTPUT_HOST_ROOT: "C:/data/output" }, "v");
    expect(env.MISSION_OUTPUT_ROOT).toBe("C:/data/output");
    expect(embeddedServerEnv(backend, "v").MISSION_OUTPUT_ROOT).toBeUndefined();
  });

  it("forwards only what Mission Control needs", () => {
    expect(embeddedServerEnv(backend, "v").POSTGRES_PASSWORD).toBeUndefined();
  });

  it("says that it runs in the desktop app, and passes the console's settings on", () => {
    expect(embeddedServerEnv(backend, "v").ENVIRONMENT).toBe("desktop");
    expect(embeddedServerEnv({ ...backend, ENVIRONMENT: "staging", STUDIO_MAX_REQUEST_BYTES: "9" }, "v")).toMatchObject({
      ENVIRONMENT: "staging",
      STUDIO_MAX_REQUEST_BYTES: "9",
    });
  });

  it("uses a per-launch desktop token instead of OPERATOR_SESSION_BYPASS when provided", () => {
    const env = embeddedServerEnv(backend, "v", "launch-secret-123");
    expect(env.MISSION_CONTROL_DESKTOP_TOKEN).toBe("launch-secret-123");
    expect(env.OPERATOR_SESSION_BYPASS).toBeUndefined();
  });
});


describe("image pre-cache candidates and throughput formatting", () => {
  it("resolves local candidates for service images", () => {
    const candidates = localImageCandidates("ghcr.io/kherrera6219/thestudio-orchestrator:v1.0.0", "v1.0.0");
    expect(candidates).toContain("thestudio-orchestrator:v1.0.0");
    expect(candidates).toContain("thestudio-orchestrator:latest");
  });

  it("never falls back to an image that belongs to theFactory", () => {
    for (const image of imagesToPull("v2.5.0")) {
      const candidates = localImageCandidates(image, "v2.5.0");
      expect(candidates.length).toBeGreaterThan(0);
      expect(candidates.filter((name) => !name.startsWith("thestudio-"))).toEqual([]);
    }
  });

  it("parses byte units correctly", () => {
    expect(parseByteUnit("100B")).toBe(100);
    expect(parseByteUnit("10KB")).toBe(10240);
    expect(parseByteUnit("1.5MB")).toBe(Math.round(1.5 * 1024 * 1024));
    expect(parseByteUnit("2GB")).toBe(2 * 1024 * 1024 * 1024);
  });

  it("parses docker pull progress lines", () => {
    const line = "e387034c44c5: Downloading [=====>                                       ]  12.3MB/114.2MB";
    const res = parsePullProgress(line);
    expect(res).not.toBeNull();
    expect(res?.layerId).toBe("e387034c44c5");
    expect(res?.phase).toBe("downloading");
    expect(res?.currentBytes).toBeGreaterThan(12 * 1024 * 1024);
    expect(res?.totalBytes).toBeGreaterThan(114 * 1024 * 1024);

    expect(parsePullProgress("Already exists")).toBeNull();
  });

  it("formats bytes and throughput cleanly", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(15 * 1024 * 1024)).toBe("15.0 MB");
    expect(formatBytes(2 * 1024 * 1024 * 1024)).toBe("2.00 GB");

    expect(formatThroughput(0)).toBe("0.0 MB/s");
    expect(formatThroughput(14.5 * 1024 * 1024)).toBe("14.5 MB/s");
  });
});

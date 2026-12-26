import { describe, expect, it } from "vitest";
import {
  COMMIT_LABEL,
  VERSION_LABEL,
  chooseImage,
  compareBuilds,
  gatewayBuild,
  makeBuild,
  parseImage,
  shouldReplaceStack,
  studioWork,
  localImagesForced,
  type LocalImage,
} from "./stack-version";

const COMMIT = "a".repeat(40);
const OTHER = "b".repeat(40);
const APP = makeBuild("2.4.0", COMMIT);

describe("running services", () => {
  const replaced = (answer: unknown, app = APP) => shouldReplaceStack(app, gatewayBuild(answer));

  it("replaces an older version, and services that don't say what they are", () => {
    expect(replaced({ ready: true, version: "2.3.0", build: COMMIT })).toBe(true);
    expect(replaced({ ready: true, service: "api-gateway" })).toBe(true);
    expect(replaced(null)).toBe(true);
    expect(replaced({ version: 2.4 })).toBe(true);
  });

  it("keeps the same version and commit", () => {
    expect(replaced({ version: "2.4.0", build: COMMIT })).toBe(false);
    expect(replaced({ version: "v2.4.0", build: COMMIT.slice(0, 12).toUpperCase() })).toBe(false);
  });

  it("replaces the same version from another commit", () => {
    expect(replaced({ version: "2.4.0", build: OTHER })).toBe(true);
  });

  it("goes by the version alone when a commit is unknown", () => {
    expect(replaced({ version: "2.4.0", build: "unknown" })).toBe(false);
    expect(replaced({ version: "2.4.0", build: OTHER }, makeBuild("2.4.0", "unknown"))).toBe(false);
    expect(replaced({ version: "2.3.0", build: "unknown" })).toBe(true);
  });

  it("never matches two unknown versions", () => {
    expect(compareBuilds(makeBuild("", ""), makeBuild("unknown", ""))).toBe("different");
  });
});

describe("local images", () => {
  const PUBLISHED = "ghcr.io/x/thestudio-orchestrator:v2.4.0";
  const LATEST = "thestudio-orchestrator:latest";
  const image = (ref: string, version?: string, commit?: string, created = 1): LocalImage => ({
    ref, build: makeBuild(version, commit), created,
  });
  const choose = (images: LocalImage[], localOnly = false) =>
    chooseImage(images, PUBLISHED, APP, localOnly)?.ref ?? null;

  it("reads docker's answer", () => {
    const labels = JSON.stringify({ [VERSION_LABEL]: "2.4.0", [COMMIT_LABEL]: COMMIT, other: "x y" });
    expect(parseImage(LATEST, `2026-12-26T08:00:00.5Z ${labels}\n`)).toEqual({
      ref: LATEST, build: APP, created: Date.parse("2026-12-26T08:00:00.5Z"),
    });
    for (const output of ["2026-12-26T08:00:00Z null", "", "odd"]) {
      expect(parseImage(LATEST, output).build).toEqual({ version: "", commit: "" });
    }
  });

  it("rejects an image without labels, of another version or of another commit", () => {
    expect(choose([image(LATEST)])).toBeNull();
    expect(choose([image(PUBLISHED)])).toBeNull();
    expect(choose([image(LATEST, "2.3.0", COMMIT)])).toBeNull();
    expect(choose([image(PUBLISHED, "2.4.0", OTHER)])).toBeNull();
  });

  it("takes a local build of this app, also over a stale copy with the release's name", () => {
    expect(choose([image(LATEST, "2.4.0", COMMIT)])).toBe(LATEST);
    expect(choose([image(LATEST, "2.4.0", "unknown")])).toBe(LATEST);
    expect(choose([image(PUBLISHED, "2.4.0", OTHER, 9), image(LATEST, "2.4.0", COMMIT)])).toBe(LATEST);
  });

  it("prefers a proven commit, then the newest, then the release's name", () => {
    expect(choose([image(PUBLISHED, "2.4.0", "", 9), image(LATEST, "2.4.0", COMMIT)])).toBe(LATEST);
    expect(choose([image(PUBLISHED, "2.4.0", COMMIT, 1), image(LATEST, "2.4.0", COMMIT, 2)])).toBe(LATEST);
    expect(choose([image(PUBLISHED, "2.4.0", COMMIT), image(LATEST, "2.4.0", COMMIT)])).toBe(PUBLISHED);
  });

  it("honours the developer switch", () => {
    expect(choose([image(PUBLISHED, "2.4.0", COMMIT), image(LATEST)], true)).toBe(LATEST);
    expect(choose([image(PUBLISHED)], true)).toBe(PUBLISHED);
    expect(choose([], true)).toBeNull();
    expect(localImagesForced({ STUDIO_USE_LOCAL_IMAGES: "1" })).toBe(true);
    expect(localImagesForced({ STUDIO_USE_LOCAL_IMAGES: "0" })).toBe(false);
    expect(localImagesForced({})).toBe(false);
  });
});

describe("is a production running", () => {
  const agents = (...ids: string[][]) => ids.map((active_production_ids) => ({ active_production_ids }));

  it("is busy while a role works on a production", () => {
    expect(studioWork({ runtime: { db_ready: true }, agents: agents([], ["p1"]) })).toBe("busy");
  });

  it("is idle only when the studio could look", () => {
    expect(studioWork({ runtime: { db_ready: true }, agents: agents([], []) })).toBe("idle");
    expect(studioWork({ runtime: { db_ready: false }, agents: agents([]) })).toBe("unknown");
    expect(studioWork({ runtime: { db_ready: true }, runtime_error: "x", agents: agents([]) })).toBe("unknown");
    expect(studioWork({ detail: "forbidden" })).toBe("unknown");
    expect(studioWork(null)).toBe("unknown");
  });
});

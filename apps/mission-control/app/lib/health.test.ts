import { describe, expect, it } from "vitest";

import { ApiError } from "./api-client";
import type { PcHealth, ServiceState } from "./electron-bridge";
import { attentionList, healthItems, studioAway, type HealthItem } from "./health";

const service = (name: string, state: ServiceState["state"] = "running"): ServiceState => ({
  service: name, label: `The ${name}`, state, detail: null,
});
const pc = (over: Partial<PcHealth> = {}): PcHealth => ({
  docker: "running",
  services: [service("postgres"), service("orchestrator"), service("jaeger")],
  drive: { freeBytes: 200e9, totalBytes: 500e9 },
  ...over,
});
const said = (id: string, state: HealthItem["state"], title = `the studio: ${id}`): HealthItem => ({
  id, area: "services", state, title, detail: "", fix: state === "ok" ? null : "Do this", since: null,
});
const away = studioAway(new TypeError("Failed to fetch"));
const states = (items: HealthItem[]) => Object.fromEntries(items.map((one) => [one.id, one.state]));

describe("the two sides together", () => {
  it.each([
    // Docker, the studio, and whose words are shown.
    ["running", "ok", "the studio: service:postgres"],
    ["running", "critical", "the studio: service:postgres"],
    ["running", "unknown", "The postgres is running"],
    ["stopped", "critical", "The postgres has stopped"],
    ["stopped", "ok", "The postgres has stopped"],
    ["stopped", "unknown", "The postgres has stopped"],
  ] as const)("Docker says %s, the studio says %s", (docker, studio, shown) => {
    const items = healthItems({ items: [said("service:postgres", studio)] }, pc({ services: [service("postgres", docker)] }));
    expect(items.find((one) => one.id === "service:postgres")!.title).toBe(shown);
  });

  it("names the part that stopped while the studio is down, and nothing else", () => {
    const items = healthItems(away, pc({ services: [service("postgres", "stopped"), service("orchestrator"), service("jaeger")] }));
    expect(attentionList(items).map((one) => one.title)).toEqual(["The postgres has stopped"]);
    expect(attentionList(items)[0].fix).toContain("Start studio");
  });

  it("says that only the way to the studio is broken when all its parts run", () => {
    expect(attentionList(healthItems(away, pc())).map((one) => one.id)).toEqual(["studio"]);
  });

  it.each([["stopped", "Docker Desktop is not running"], ["missing", "Docker Desktop is not installed"]] as const)(
    "blames Docker once when it is %s",
    (docker, title) => {
      const down = [service("postgres", "stopped"), service("orchestrator", "stopped")];
      const items = healthItems(away, pc({ docker, services: down }));
      expect(attentionList(items).map((one) => one.title)).toEqual([title]);
      expect(states(items)).toMatchObject({ "service:postgres": "unknown", "service:orchestrator": "unknown" });
    },
  );

  it("does not call a service without which films go on a disaster", () => {
    const items = healthItems({ items: [] }, pc({ services: [service("jaeger", "stopped"), service("postgres", "starting")] }));
    expect(states(items)).toMatchObject({ "service:jaeger": "warning", "service:postgres": "warning" });
  });

  it("says plainly what a browser can't know", () => {
    const [one, ...others] = healthItems(away, null);
    expect(others).toEqual([]);
    expect(one.detail).toContain("can't see which part");
    expect(one.fix).toContain("theStudio's own window");
  });

  it("tells a refusal from a studio that is gone", () => {
    const refused = studioAway(new ApiError("This key may not look.", 403));
    expect(healthItems(refused, null)[0]).toMatchObject({ title: "The studio did not let the console look" });
    for (const status of [404, 408, 502, 503]) expect(studioAway(new ApiError("x", status))).toMatchObject({ refused: false });
  });

  it.each([[200e9, "ok"], [19e9, "warning"], [4e9, "critical"]])("looks at the PC's drive: %d bytes", (freeBytes, state) => {
    const items = healthItems({ items: [] }, pc({ drive: { freeBytes, totalBytes: 500e9 } }));
    expect(states(items)["disk:pc"]).toBe(state);
  });

  it("puts what is worst first", () => {
    const items = [said("a", "warning"), said("b", "ok"), said("c", "critical"), said("d", "unknown")];
    expect(attentionList(items).map((one) => one.id)).toEqual(["c", "a"]);
  });
});

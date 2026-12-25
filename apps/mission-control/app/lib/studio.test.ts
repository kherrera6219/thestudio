import { describe, expect, it } from "vitest";

import type { StudioAsset } from "./api-client";
import {
  artDecisions,
  capStop,
  capUsedPercent,
  changeCost,
  changesTotal,
  firstCut,
  masterShots,
  missingReferences,
  productionStatusLabel,
  productionStatusTone,
  shotVerdictTone,
  takesByShot,
  timelineSegments,
  usd,
} from "./studio";
import type { StudioChange, StudioChangePlan, StudioMaster } from "./api-client";

describe("studio helpers", () => {
  it("labels and colors production statuses", () => {
    expect(productionStatusLabel("in_review")).toBe("Ready to screen");
    expect(productionStatusLabel("odd_state")).toBe("odd state");
    expect(productionStatusTone("delivered")).toBe("healthy");
    expect(productionStatusTone("in_review")).toBe("warning");
    expect(productionStatusTone("brief_locked")).toBe("info");
    expect(productionStatusTone("in_production")).toBe("info");
    expect(productionStatusTone("cancelled")).toBe("critical");
    expect(productionStatusTone("draft")).toBe("neutral");
  });

  it("formats money and cap use", () => {
    expect(usd(3.5)).toBe("$3.50");
    expect(usd(null)).toBe("-");
    expect(usd(Number.NaN)).toBe("-");
    expect(capUsedPercent(5, 20)).toBe(25);
    expect(capUsedPercent(30, 20)).toBe(100);
    expect(capUsedPercent(null, 20)).toBe(0);
    expect(capUsedPercent(5, 0)).toBeNull();
    expect(capUsedPercent(5, null)).toBeNull();
  });

  it("lays shots end to end", () => {
    expect(
      timelineSegments([
        { id: "s1", duration_s: 3, description: "open" },
        { id: "s2", duration_s: null },
        { id: "s3", duration_s: 4.5 },
      ]),
    ).toEqual([
      { shotId: "s1", startS: 0, durationS: 3, label: "open" },
      { shotId: "s2", startS: 3, durationS: 0, label: "s2" },
      { shotId: "s3", startS: 3, durationS: 4.5, label: "s3" },
    ]);
  });

  it("colors QC verdicts", () => {
    expect(shotVerdictTone("pass")).toBe("healthy");
    expect(shotVerdictTone("redo")).toBe("warning");
    expect(shotVerdictTone("escalate")).toBe("critical");
    expect(shotVerdictTone(undefined)).toBe("neutral");
  });

  it("picks the rejected references out of a run", () => {
    const rejected = { reference: "character:pip", asset_id: "a1", art_review: true, reason: "x", issues: ["six fingers"] };
    expect(artDecisions({ shoot: { decisions: [rejected, { shot_id: "s1", reason: "safety" }, null] } })).toEqual([
      rejected,
    ]);
    expect(artDecisions({ shoot: { decisions: "bad" } })).toEqual([]);
    expect(artDecisions(undefined)).toEqual([]);
  });

  it("picks the references that have no picture", () => {
    const missing = { reference: "character:pip", missing: true, remake: false, reason: "broken" };
    const art = { reference: "character:mara", asset_id: "a1", art_review: true, reason: "x", issues: [] };
    expect(missingReferences({ shoot: { decisions: [missing, art, null] } })).toEqual([missing]);
    expect(missingReferences(undefined)).toEqual([]);
  });

  it("screens the whole film first, not the pieces made after it", () => {
    const master = (asset_id: string, metadata: StudioMaster["metadata"]): StudioMaster => ({
      asset_id,
      role: "master",
      duration_s: 60,
      width: 1920,
      height: 1080,
      created_at: "2026-12-24T09:00:00Z",
      metadata,
    });
    const piece = { label: "x", duration_s: 5, shot_ids: [] };
    const act = master("act", { revision: 2, act: { ...piece, number: 1, title: "One" } });
    const old = master("old", { revision: 1 });
    const newestFirst = [
      master("trailer", { revision: 2, trailer: { ...piece, acts: [1] } }),
      act,
      master("cutdown", { revision: 2, cutdown: { ...piece, key: "c" } }),
      master("vertical", { revision: 2 }),
      master("wide", { revision: 2 }),
      old,
    ];
    expect(firstCut(newestFirst)?.asset_id).toBe("wide");
    // Only pieces in the newest render: never fall back to an older film.
    expect(firstCut([act, old])?.asset_id).toBe("act");
    expect(firstCut([])).toBeNull();
  });

  it("takes a cut's timeline from the shots it holds", () => {
    const planned = [
      { id: "s1", duration_s: 3, description: "open" },
      { id: "s2", duration_s: 5, description: "chase" },
      { id: "s3", duration_s: 4, description: "end" },
    ];
    const cutdown = { metadata: { shots: ["s3", "s1"], shot_seconds: [2, 3] } };
    expect(timelineSegments(masterShots(cutdown, planned))).toEqual([
      { shotId: "s3", startS: 0, durationS: 2, label: "end" },
      { shotId: "s1", startS: 2, durationS: 3, label: "open" },
    ]);
    // Cuts rendered before the lengths were recorded use the planned ones.
    expect(masterShots({ metadata: { shots: ["s2"] } }, planned)).toEqual([planned[1]]);
    expect(masterShots(null, planned)).toEqual(planned);
  });

  it("says which cap stopped a run", () => {
    const stopped = (reason: string, cap = 20) => ({
      cost_cap_usd: cap,
      metadata: { pipeline: { shoot: { stop_reason: reason } } },
    });
    const own = "this $4.00 job would pass the production's $20.00 cap ($18.00 spent)";
    expect(capStop(stopped(own))).toBe("production");
    expect(capStop(stopped(own, 30))).toBeNull();
    expect(capStop(stopped("this $4.00 job would pass the $1,500.00 monthly cap"))).toBe("monthly");
    expect(capStop(stopped("the shoot is complete"))).toBeNull();
    expect(capStop({ cost_cap_usd: 5, metadata: {} })).toBeNull();
  });

  it("lists each shot's playable takes, first take first", () => {
    const asset = (id: string, shot: string | null, at: string, extra: Partial<StudioAsset> = {}) =>
      ({ asset_id: id, kind: "video", shot_id: shot, uri: `s3://b/${id}`, created_at: at, ...extra }) as StudioAsset;
    const takes = takesByShot([
      asset("b", "s1", "2026-12-24T10:05:00Z"),
      asset("a", "s1", "2026-12-24T10:00:00Z"),
      asset("dry", "s2", "2026-12-24T10:00:00Z", { uri: "dryrun://video/x.mp4" }),
      asset("gone", "s2", "2026-12-24T10:00:00Z", { uri: "purged://gone" }),
      asset("voice", "s2", "2026-12-24T10:00:00Z", { kind: "voice" }),
      asset("loose", null, "2026-12-24T10:00:00Z"),
    ]);
    expect([...takes.keys()]).toEqual(["s1"]);
    expect(takes.get("s1")?.map((take) => take.asset_id)).toEqual(["a", "b"]);
  });
});

describe("the price of changes", () => {
  const change = (over: Partial<StudioChange>): StudioChange => ({
    id: "c1",
    kind: "film",
    shot_id: "s1",
    shots: ["s1"],
    change: "",
    fields: {},
    other_usd: 0,
    ...over,
  });
  const plan = (items: StudioChange[], waiting: string[] = []): StudioChangePlan => ({
    id: "chg-1",
    read_by: "Director",
    items,
    not_done: [],
    waiting,
    shot_costs: { s1: 2, s2: 3, s3: 5 },
    total_usd: 0,
  });

  it("films a shot once however many changes touch it", () => {
    const items = [change({}), change({ id: "c2", kind: "look", shot_id: null, shots: ["s1", "s2"], other_usd: 0.1 })];
    expect(changesTotal(plan(items), items)).toBeCloseTo(5.1);
    expect(changeCost(plan(items, ["s3"]), items[0])).toBe(2);
  });

  it("counts shots still waiting, but not one that is left out", () => {
    expect(changesTotal(plan([], ["s3"]), [])).toBe(5);
    expect(changesTotal(plan([], ["s3"]), [change({ kind: "leave_out", shot_id: "s3", shots: ["s3"] })])).toBe(0);
  });

  it("films a shot that comes back only when it never was", () => {
    expect(changeCost(plan([]), change({ kind: "bring_back" }))).toBe(0);
    expect(changeCost(plan([]), change({ kind: "bring_back", never_filmed: true }))).toBe(2);
  });
});

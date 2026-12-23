import { describe, expect, it } from "vitest";

import {
  artDecisions,
  capUsedPercent,
  productionStatusLabel,
  productionStatusTone,
  shotVerdictTone,
  timelineSegments,
  usd,
} from "./studio";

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
});

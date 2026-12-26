import { describe, expect, it } from "vitest";

import {
  answersMessage,
  briefLines,
  optionParts,
  producerUpdate,
  questionOptions,
  runtimeText,
  scriptStatus,
  stageIndex,
  suggestedCap,
  suggestedOption,
  workingTitle,
} from "./producer";

const LOOK = {
  id: "visual_style",
  question: "What should it look like?",
  options: ["photoreal", "stylized"],
  recommended_default: "stylized",
};

describe("producer helpers", () => {
  it("makes a working title from the first words of the idea", () => {
    expect(workingTitle("a paper boat crosses a rainy city at night. It is lost.")).toBe(
      "A paper boat crosses a rainy",
    );
    expect(workingTitle("Paper Boat")).toBe("Paper Boat");
    expect(workingTitle("  ")).toBe("Untitled");
    expect(workingTitle("x".repeat(200))).toHaveLength(60);
  });

  it("shows options in plain words and finds the suggested one", () => {
    expect(optionParts("Short (Recommended) — 15 seconds to 3 minutes")).toEqual({
      name: "Short",
      detail: "15 seconds to 3 minutes",
    });
    expect(optionParts("photoreal").name).toBe("Lifelike");
    expect(suggestedOption(LOOK)).toBe("stylized");
    expect(suggestedOption({ ...LOOK, recommended_default: null })).toBe("");
    expect(questionOptions({ id: "a", question: "b", recommended_default: "Swap it" })).toEqual(["Swap it"]);
  });

  it("sends only the questions that were answered", () => {
    const other = { id: "tone", question: "What mood?", options: [] };
    expect(answersMessage([LOOK, other], { visual_style: "photoreal" })).toBe("What should it look like? Lifelike");
  });

  it("reads the brief back in plain words", () => {
    const lines = briefLines({ target_runtime_s: 75, platforms: ["tiktok", "youtube"], logline: "A boat." });
    expect(Object.fromEntries(lines.map((line) => [line.key, line.value]))).toEqual({
      logline: "A boat.",
      content_type: "",
      target_runtime_s: "1 min 15 s",
      visual_style: "",
      tone: "",
      audience: "",
      platforms: "TikTok, YouTube",
    });
    expect(runtimeText(45)).toBe("45 seconds");
    expect(runtimeText(60)).toBe("1 minute");
    expect(runtimeText(undefined)).toBe("");
  });

  it("suggests a cap above the estimate", () => {
    expect(suggestedCap(12.5)).toBe(15);
    expect(suggestedCap(0)).toBeNull();
    expect(suggestedCap(null)).toBeNull();
  });

  it("tells the person where the production is", () => {
    const at = (status: string, state = {}) =>
      producerUpdate(
        { status, cost_estimate_usd: 12.5, cost_cap_usd: 20 },
        { shots: 0, running: false, stopped: false, artWaiting: 0, ...state },
      );
    expect(at("brief_locked")).toContain("under $20.00");
    expect(at("brief_locked", { shots: 9 })).toContain("9 shots, about $12.50");
    expect(at("in_production", { running: true })).toContain("We're shooting");
    expect(at("in_production", { interrupted: true })).toContain("we pick up from there");
    expect(at("in_production", { interrupted: true, running: true })).toContain("We're shooting");
    expect(at("in_production", { artWaiting: 2 })).toContain("2 reference images");
    expect(at("in_production", { stopped: true })).toContain("stopped");
    expect(at("in_production", { stopped: true, notesWaiting: true })).toContain("until you agree");
    expect(at("in_production", { running: true, notesWaiting: true })).toContain("We're shooting");
    expect(at("in_production", { running: true, stopping: true })).toContain("Nothing new is started");
    expect(at("in_production", { stoppedByYou: true })).toContain("stopped, as you asked");
    expect(at("in_review")).toContain("screening room");
    expect(at("draft")).toBe("");
    expect(stageIndex("in_review")).toBe(3);
    expect(stageIndex("cancelled")).toBe(-1);
  });

  it("reads the script outcome from the production", () => {
    expect(scriptStatus({ script: { status: "needs_revision" } })).toBe("needs_revision");
    expect(scriptStatus({ script: { status: "needs_approval" }, cost_hold: { estimate_usd: 9 } })).toBe("needs_approval");
    expect(scriptStatus({ script: { status: "needs_approval" } })).toBe("ready");
    expect(scriptStatus({})).toBe("");
  });
});

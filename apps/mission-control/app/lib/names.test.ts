import { describe, expect, it } from "vitest";

import { keyName, laneName, madeWith, modelName, providerName, roleName, serviceName, settingName, tableName } from "./names";

describe("plain names", () => {
  it.each([
    ["STUDIO-05-SCREENWRITER-API-KEY", "Screenwriter key"],
    ["XAI-API-KEY", "xAI video key"],
    ["GEMINI-API-KEY", "Google Gemini key"],
    ["ACTIVE-LLM-ROUTE", "Main language model"],
    ["SOME-NEW-SLOT", "Some new slot"],
  ])("the key %s is the %s", (slot, name) => {
    expect(keyName(slot)).toBe(name);
  });

  it("names roles, also ones it has not heard of", () => {
    expect(roleName("studio-05-screenwriter")).toBe("Screenwriter");
    expect(roleName("STUDIO-77-STUNT-DRIVER")).toBe("Stunt driver");
  });

  it("names what made a file, as far as that is known", () => {
    expect(madeWith("gemini", "nano-banana-2")).toBe("Google Gemini, Nano Banana 2");
    expect(madeWith("elevenlabs", null)).toBe("ElevenLabs");
    expect(madeWith(null, undefined)).toBe("");
    expect(modelName("gpt-6.1-terrea")).toBe("GPT-6.1 Terra");
    expect(modelName("tts-2")).toBe("TTS 2");
    expect(providerName("new-maker")).toBe("New maker");
  });

  it("names the parts of the studio", () => {
    expect(serviceName("render-worker")).toBe("The film renderer");
    expect(serviceName("STUDIO-05-SCREENWRITER")).toBe("Screenwriter");
    expect(serviceName("render_farm")).toBe("Render farm");
    expect(laneName("alpha")).toBe("Orders");
    expect(laneName("zeta")).toBe("Zeta");
    expect(tableName("production_takes")).toBe("Takes");
    expect(settingName("STUDIO_MONTHLY_CAP_USD")).toBe("Monthly cap in dollars");
  });
});

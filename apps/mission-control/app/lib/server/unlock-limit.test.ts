import { beforeEach, describe, expect, it } from "vitest";
import { clearWrongKeys, recordWrongKey, unlockWaitSeconds } from "./unlock-limit";

describe("unlock limit", () => {
  beforeEach(() => clearWrongKeys());

  it("waits after five wrong keys, longer each time, and never past 15 minutes", () => {
    for (let i = 0; i < 4; i += 1) recordWrongKey(0);
    expect(unlockWaitSeconds(0)).toBe(0);
    recordWrongKey(0);
    expect(unlockWaitSeconds(0)).toBe(30);
    expect(unlockWaitSeconds(30_000)).toBe(0);
    recordWrongKey(30_000);
    expect(unlockWaitSeconds(30_000)).toBe(60);
    for (let i = 0; i < 40; i += 1) recordWrongKey(0);
    expect(unlockWaitSeconds(0)).toBe(900);
  });

  it("starts over after the right key", () => {
    for (let i = 0; i < 6; i += 1) recordWrongKey(0);
    clearWrongKeys();
    expect(unlockWaitSeconds(0)).toBe(0);
  });
});

// @vitest-environment node
import { describe, expect, it } from "vitest";

import { formatDateTime, formatFileSize, humanizeState } from "./format";

describe("format", () => {
  it("writes codes as words", () => {
    expect(humanizeState("IN_REVIEW")).toBe("In Review");
    expect(humanizeState(null)).toBe("Unknown");
  });

  it("does not show a broken date", () => {
    expect(formatDateTime("not a date")).toBe("Unknown");
  });

  it.each([
    [0, "0 bytes"],
    [999, "999 bytes"],
    [1500, "1.5 KB"],
    [250_000_000, "250 MB"],
    [3e15, "3000 TB"],
  ])("writes %d bytes as %s", (bytes, words) => {
    expect(formatFileSize(bytes)).toBe(words);
  });
});

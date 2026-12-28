// @vitest-environment node
import { describe, expect, it } from "vitest";

import { formatAge, formatDateTime, formatFileSize, humanizeState } from "./format";

describe("format", () => {
  it.each([
    ["2026-12-26T11:59:50Z", "just now"],
    ["2026-12-26T11:59:00Z", "1 minute ago"],
    ["2026-12-26T09:00:00Z", "3 hours ago"],
    ["2026-12-24T12:30:00Z", "47 hours ago"],
    ["2026-12-24T12:00:00Z", "2 days ago"],
    ["never", "at an unknown time"],
  ])("tells the age of %s", (at, age) => {
    expect(formatAge(at, Date.parse("2026-12-26T12:00:00Z"))).toBe(age);
  });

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

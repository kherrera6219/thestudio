import { describe, expect, it } from "vitest";

import { safeFileName } from "./video-files";

describe("safeFileName", () => {
  it("keeps ordinary titles and drops what Windows refuses", () => {
    expect(safeFileName("Paper Boat - TikTok 9:16")).toBe("Paper Boat - TikTok 9 16");
    expect(safeFileName('..\\..\\a/b "c"?.')).toBe("a b c");
    expect(safeFileName("Café 雨 - shot s1")).toBe("Café 雨 - shot s1");
  });

  it("never returns an empty or reserved name", () => {
    expect(safeFileName(" ?? ")).toBe("video");
    expect(safeFileName("con")).toBe("_con");
    expect(safeFileName("NUL.txt")).toBe("_NUL.txt");
    expect(safeFileName("x".repeat(300))).toHaveLength(120);
  });
});

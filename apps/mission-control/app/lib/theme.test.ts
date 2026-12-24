import { describe, expect, it } from "vitest";

import { asTheme } from "./theme";

describe("asTheme", () => {
  it("is dark unless light or the system setting was picked", () => {
    expect(asTheme("light")).toBe("light");
    expect(asTheme("dark")).toBe("dark");
    expect(asTheme("system")).toBe("system");
    expect(asTheme("violet")).toBe("dark");
    expect(asTheme(null)).toBe("dark");
  });
});

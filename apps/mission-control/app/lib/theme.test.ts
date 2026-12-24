import { describe, expect, it } from "vitest";

import { asTheme } from "./theme";

describe("asTheme", () => {
  it("keeps light and dark and treats anything else as the system setting", () => {
    expect(asTheme("light")).toBe("light");
    expect(asTheme("dark")).toBe("dark");
    expect(asTheme("violet")).toBe("system");
    expect(asTheme(null)).toBe("system");
  });
});

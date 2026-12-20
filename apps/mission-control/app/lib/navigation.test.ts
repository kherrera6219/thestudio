import { describe, expect, it } from "vitest";
import { NAV_GROUPS, NAV_ITEMS, isNavItemActive } from "./navigation";

describe("navigation helpers", () => {
  it("flattens NAV_GROUPS into NAV_ITEMS and lists only studio pages", () => {
    expect(NAV_GROUPS.length).toBeGreaterThanOrEqual(3);
    expect(NAV_ITEMS.some((item) => item.href === "/productions")).toBe(true);
    expect(NAV_ITEMS.some((item) => item.href === "/screening")).toBe(true);
    expect(NAV_ITEMS.some((item) => item.href.startsWith("/missions"))).toBe(false);
  });

  it("highlights only the longest matching nav item on nested routes", () => {
    expect(isNavItemActive("/", "/")).toBe(true);
    expect(isNavItemActive("/productions", "/")).toBe(false);
    expect(isNavItemActive("/productions/detail", "/productions")).toBe(true);
    expect(isNavItemActive("/productions/detail", "/screening")).toBe(false);
    const nested = [
      { href: "/a", label: "A", description: "" },
      { href: "/a/b", label: "B", description: "" },
    ];
    expect(isNavItemActive("/a/b", "/a/b", nested)).toBe(true);
    expect(isNavItemActive("/a/b", "/a", nested)).toBe(false);
  });
});

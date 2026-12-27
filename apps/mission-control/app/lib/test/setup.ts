import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import { resetNavigation } from "./navigation";

// Pages read their address and move on through the router; ./navigation holds both.
vi.mock("next/navigation", async () => (await import("./navigation")).nextNavigation);

// jsdom does no layout, so it has nothing to scroll.
if (typeof Element !== "undefined") {
  Element.prototype.scrollIntoView = () => undefined;
}

afterEach(() => {
  cleanup();
  resetNavigation();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  if (typeof window !== "undefined") {
    window.localStorage.clear();
    window.sessionStorage.clear();
    delete window.electronAPI;
  }
});

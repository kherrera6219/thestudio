import { render } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { DesktopNavigation } from "./desktop-navigation";

const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

afterEach(() => { delete window.electronAPI; });

it("opens the page that the desktop app asks for, and stops listening when it goes", () => {
  let ask: (route: string) => void = () => undefined;
  const stop = vi.fn();
  window.electronAPI = { onNavigate: (listener: typeof ask) => { ask = listener; return stop; } } as unknown as typeof window.electronAPI;
  const { unmount } = render(<DesktopNavigation />);
  ask("/settings#backups");
  ask("https://evil.example/");
  expect(push.mock.calls).toEqual([["/settings#backups"]]);
  unmount();
  expect(stop).toHaveBeenCalled();
});

it("does nothing in a browser", () => {
  expect(render(<DesktopNavigation />).container).toBeEmptyDOMElement();
});

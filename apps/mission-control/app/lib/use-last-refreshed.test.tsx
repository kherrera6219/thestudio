import { act, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { useLastRefreshed } from "./use-last-refreshed";

function Age({ at }: { at: string | null }) {
  return <p>{useLastRefreshed(at) ?? "never"}</p>;
}

it("says how old the data is, and keeps counting", () => {
  vi.useFakeTimers({ now: Date.parse("2026-12-20T10:00:00Z") });
  const { rerender } = render(<Age at={null} />);
  expect(screen.getByText("never")).toBeVisible();
  rerender(<Age at="2026-12-20T10:00:00Z" />);
  expect(screen.getByText("just now")).toBeVisible();
  for (const [seconds, words] of [
    [30, "30s ago"],
    [90, "2m ago"],
    [7200, "2h ago"],
  ] as const) {
    act(() => vi.advanceTimersByTime(seconds * 1000));
    expect(screen.getByText(words)).toBeVisible();
  }
});

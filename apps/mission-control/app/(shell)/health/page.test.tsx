import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { HealthItem } from "../../lib/api-client";
import type { PcHealth } from "../../lib/electron-bridge";
import { later, refuse, serve, unreachable } from "../../lib/test/gateway";
import HealthPage from "./page";

const HEALTH = "GET /v1/operations/health";
const one = (id: string, over: Partial<HealthItem> = {}): HealthItem => ({
  id, area: "services", state: "ok", title: `${id} is running`, detail: "It answers.", fix: null, since: null, ...over,
});
const answer = (...items: HealthItem[]) => ({ checked_at: "2026-12-26T09:00:00Z", items });
const well = answer(
  one("service:postgres"), one("disk", { area: "disk", title: "200.0 GB free" }),
  one("backup", { area: "backups", title: "The backups are up to date" }),
);

function desktop(pcHealth: () => Promise<PcHealth>) {
  window.electronAPI = { pcHealth } as unknown as Window["electronAPI"];
}
const pc = (state: "running" | "stopped"): PcHealth => ({
  docker: "running",
  services: [
    { service: "postgres", label: "The database", state, detail: null },
    { service: "orchestrator", label: "The studio service", state: "running", detail: null },
  ],
  drive: { freeBytes: 200e9, totalBytes: 500e9 },
});

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
});
afterEach(() => {
  vi.useRealTimers();
  delete window.electronAPI;
});

describe("Health", () => {
  it("says that everything is all right, and shows each check in words", async () => {
    serve({ [HEALTH]: well });
    render(<HealthPage />);
    expect(await screen.findByText("Everything is all right")).toBeVisible();
    expect(within(screen.getByRole("region", { name: "Disk space" })).getByText("200.0 GB free")).toBeVisible();
    expect(screen.queryByRole("region", { name: "Spending" })).not.toBeInTheDocument();
    expect(screen.getByText(/In a browser, this page knows only what the studio tells it/)).toBeVisible();
  });

  it("shows what is wrong with what to do, the film's title, its number and the way there", async () => {
    const job = one("job:7", {
      area: "jobs", state: "warning", title: "The shoot failed", detail: "Nothing has run there since.",
      fix: "Open the film and start this step again.", since: "2026-12-26T08:00:00Z",
      production_id: "prod-1", request_id: "k7f3-92qd-4m8x",
    });
    const errors = one("errors", {
      area: "errors", state: "warning", title: "2 errors in the past hour", detail: "", fix: "Try again.",
      since: "2026-12-26T08:00:00Z", count: 2, references: ["aaaa-bbbb-cccc", "dddd-eeee-ffff"],
    });
    serve({ [HEALTH]: answer(job, errors), "GET /v1/productions/prod-1": { production_id: "prod-1", title: "Paper Boat" } });
    render(<HealthPage />);
    const [first, second] = within(await screen.findByRole("list", { name: "Needs attention" })).getAllByRole("listitem");
    expect(first).toHaveTextContent("The shoot failed");
    expect(await within(first).findByText(/Paper Boat/)).toBeVisible();
    expect(first).toHaveTextContent("What to do: Open the film and start this step again.");
    expect(first).toHaveTextContent("k7f3-92qd-4m8x");
    expect(within(first).getByRole("link", { name: "Open the film" })).toHaveAttribute("href", "/productions/detail?id=prod-1");
    expect(first).toHaveTextContent(/Since 12/);
    expect(second).toHaveTextContent(/Last one: 12/);
    expect(second).toHaveTextContent("Newest references: aaaa-bbbb-cccc");
    expect(screen.getByText("2 things need you.")).toBeVisible();
  });

  it("names a stopped part within 30 seconds, while the whole studio is down", async () => {
    const server = serve({ [HEALTH]: well });
    let database: "running" | "stopped" = "running";
    desktop(async () => pc(database));
    render(<HealthPage />);
    expect(await screen.findByText("Everything is all right")).toBeVisible();

    database = "stopped";
    // The slowest case: the studio takes the request and never answers it.
    server.set(HEALTH, () => later().promise);
    await act(() => vi.advanceTimersByTimeAsync(29_000));
    const list = screen.getByRole("list", { name: "Needs attention" });
    expect(within(list).getByRole("heading")).toHaveTextContent("The database has stopped");
    expect(list).toHaveTextContent("Start studio");
  });

  it("says in a browser that it can't tell which part stopped, and comes back by itself", async () => {
    const server = serve({ [HEALTH]: unreachable });
    render(<HealthPage />);
    expect(await screen.findByRole("heading", { name: "The studio does not answer" })).toBeVisible();
    expect(screen.getByText(/can't see which part/)).toBeVisible();
    expect(screen.queryByText("Everything is all right")).not.toBeInTheDocument();
    server.set(HEALTH, well);
    await act(() => vi.advanceTimersByTimeAsync(10_500));
    expect(screen.getByText("Everything is all right")).toBeVisible();
  });

  it("looks again when asked, and says when the studio refused", async () => {
    const server = serve({ [HEALTH]: well });
    render(<HealthPage />);
    await screen.findByText("Everything is all right");
    server.set(HEALTH, () => refuse(403, "This key may not look."));
    await userEvent.click(screen.getByRole("button", { name: "Check now" }));
    expect(await screen.findByRole("heading", { name: "The studio did not let the console look" })).toBeVisible();
    expect(screen.getByText(/This key may not look\. Reference: /)).toBeVisible();
  });
});

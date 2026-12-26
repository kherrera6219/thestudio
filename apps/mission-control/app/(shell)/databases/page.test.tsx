import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { DialogProvider } from "../../components/dialog-provider";
import { health, summary } from "../../lib/test/fixtures";
import { refuse, serve, unreachable } from "../../lib/test/gateway";
import type { OperationsSummary } from "../../lib/types";
import DatabasesPage from "./page";

const diagnostics = {
  pool: { initialized: true, min_size: 1, max_size: 10, pool_size: 4, pool_available: 3, requests_waiting: 0 },
  latest_migration_version: "021",
  migration_count: 21,
  table_counts: { studio_productions: 1200 },
  retention_days_default: 90,
};

function show(over: Partial<OperationsSummary> = {}, routes: Parameters<typeof serve>[0] = {}) {
  const server = serve({
    "GET /v1/operations/summary": summary(over),
    "GET /health": health(),
    ...routes,
  });
  render(
    <DialogProvider>
      <DatabasesPage />
    </DialogProvider>,
  );
  return server;
}

const store = async (name: string) =>
  within((await screen.findByRole("heading", { name })).closest<HTMLElement>("li")!);

describe("Databases", () => {
  it("shows each store's state and the schema", async () => {
    show({ database_diagnostics: diagnostics });
    expect(screen.getByText("Collecting database diagnostics...")).toBeVisible();
    expect(await screen.findByText("V021 (21 applied)")).toBeVisible();
    expect(screen.getByText("4 open / 3 idle (min 1, max 10)")).toBeVisible();
    expect(screen.getByRole("table", { name: "PostgreSQL table row estimates" })).toHaveTextContent("1,200");
    expect((await store("State Graph")).getByRole("status", { name: "Healthy" })).toBeVisible();
    expect((await store("Observability Pipeline")).getByRole("status", { name: "Disabled" })).toBeVisible();
  });

  it("offers to try a broken store again", async () => {
    const runtime = summary().runtime;
    const server = show(
      { runtime: { ...runtime, db_ready: false, object_storage_ready: false, consumer_running: false } },
      { "GET /health": health({ redis_healthy: false }) },
    );
    const graph = await store("State Graph");
    expect(await graph.findByText("Database dependency unavailable.")).toBeVisible();
    expect(await (await store("Artifact Store")).findByText("Object storage is enabled but not ready.")).toBeVisible();
    expect(screen.getByRole("status", { name: "Stopped" })).toBeVisible();
    server.set("GET /v1/operations/summary", summary());
    await userEvent.click(graph.getByRole("button", { name: "Retry Connection" }));
    expect(await graph.findByRole("status", { name: "Healthy" })).toBeVisible();
  });

  it("tells a stack that is off from one that answers with an error", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const server = show({}, { "GET /v1/operations/summary": unreachable });
    expect(await screen.findByText("Database diagnostics are running in offline mode")).toBeVisible();
    server.set("GET /v1/operations/summary", () => refuse(500, "Pool exhausted"));
    await act(() => vi.advanceTimersByTimeAsync(10_000));
    expect(await screen.findByRole("alert")).toHaveTextContent("Pool exhausted");
    expect(screen.queryByText(/offline mode/)).not.toBeInTheDocument();
  });

  it("deletes old event records only after the person agrees", async () => {
    const server = show(
      { database_diagnostics: diagnostics },
      {
        "POST /v1/maintenance/prune-audit": {
          retention_days: 90,
          total_rows_deleted: 7,
          tables: [{ table_name: "audit", rows_deleted: 7 }],
        },
      },
    );
    const prune = await screen.findByRole("button", { name: "Delete old event records" });
    await userEvent.click(prune);
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(server.sent("POST /v1/maintenance/prune-audit")).toEqual([]);
    await userEvent.click(prune);
    await userEvent.click(screen.getByRole("button", { name: "Delete old records" }));
    expect(await screen.findByText("7 event records older than 90 days deleted.")).toBeVisible();
    server.set("POST /v1/maintenance/prune-audit", () => refuse(500, "Locked"));
    await waitFor(() => expect(prune).toBeEnabled());
    await userEvent.click(prune);
    await userEvent.click(screen.getByRole("button", { name: "Delete old records" }));
    expect(await screen.findByText("The old records were not deleted: Locked")).toBeVisible();
  });
});

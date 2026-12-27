import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { AT } from "../../lib/test/fixtures";
import { later, refuse, serve } from "../../lib/test/gateway";
import AlertsPage from "./page";

const alert = (id: string, over: object = {}) => ({
  alert_id: id,
  severity: "high",
  state: "open",
  title: `Alert ${id}`,
  source: "render_worker",
  created_at: AT,
  recommendation: "Restart the worker",
  ...over,
});

function show(alerts: object) {
  const server = serve({ "GET /v1/operations/alerts": alerts });
  render(<AlertsPage />);
  return server;
}

const card = async (title: string) =>
  within((await screen.findByRole("heading", { name: title })).closest<HTMLElement>("li")!);

describe("Alerts", () => {
  it("acknowledges an alert, then resolves it", async () => {
    const saving = later<object>();
    const server = show([alert("a/1")]);
    server.set("POST /v1/operations/alerts/a%2F1/state", () => saving.promise);
    const one = await card("Alert a/1");
    expect(one.getByText("Restart the worker")).toBeVisible();
    expect(screen.getByText("Open alerts: 1")).toBeVisible();
    await userEvent.click(one.getByRole("button", { name: "Acknowledge" }));
    expect(one.getByRole("button", { name: "Saving..." })).toBeDisabled();
    saving.answer({});
    await userEvent.click(await one.findByRole("button", { name: "Mark resolved" }));
    expect(await one.findByRole("status", { name: "Resolved" })).toBeVisible();
    expect(one.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByText("Open alerts: 0")).toBeVisible();
    expect(server.sent("POST /v1/operations/alerts/a%2F1/state")).toEqual([
      { state: "acknowledged" },
      { state: "resolved" },
    ]);
  });

  it("leaves the alert as it was when saving fails", async () => {
    const server = show([alert("a")]);
    server.set("POST /v1/operations/alerts/a/state", () => refuse(500, "Database is down"));
    const one = await card("Alert a");
    await userEvent.click(one.getByRole("button", { name: "Acknowledge" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Unable to update alertDatabase is down");
    expect(one.getByRole("button", { name: "Acknowledge" })).toBeEnabled();
  });

  it("filters by severity", async () => {
    show([alert("a"), alert("b", { severity: "low", state: "acknowledged" })]);
    await card("Alert a");
    await userEvent.click(screen.getByRole("button", { name: "Low" }));
    expect(screen.getAllByRole("heading", { level: 3 }).map((title) => title.textContent)).toEqual(["Alert b"]);
    await userEvent.click(screen.getByRole("button", { name: "Critical" }));
    expect(screen.getByText("No alerts match this severity")).toBeVisible();
  });

  it("tells loading, empty and broken apart", async () => {
    const answer = later<object>();
    show(() => answer.promise);
    expect(screen.getByText("Collecting live alert signals...")).toBeVisible();
    answer.answer([]);
    expect(await screen.findByText("No active alerts")).toBeVisible();
  });

  it("does not call it quiet when the alerts can't be read", async () => {
    show(() => refuse(503, "Starting up"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Alert signals are unavailable");
    expect(screen.queryByText("No active alerts")).not.toBeInTheDocument();
  });
});

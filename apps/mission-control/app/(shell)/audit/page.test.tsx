import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AT, production } from "../../lib/test/fixtures";
import { refuse, serve } from "../../lib/test/gateway";
import AuditPage from "./page";

const event = (over: object = {}) => ({
  production_id: "prod-1",
  previous_state: "draft",
  new_state: "in_production",
  event_type: "PRODUCTION_IN_PRODUCTION",
  ts: "2026-12-22T10:00:00Z",
  ...over,
});
const alert = (severity: string, id = severity) => ({
  alert_id: id,
  severity,
  state: "open",
  title: `${severity} alert`,
  source: "render",
  created_at: "2026-12-21T10:00:00Z",
  recommendation: "",
});

function show(over: Parameters<typeof serve>[0] = {}) {
  const server = serve({
    "GET /v1/productions": { productions: [production({ title: 'The "Red" Boat', status: "in_review" })] },
    "GET /v1/operations/alerts": [alert("high"), alert("medium"), alert("low")],
    "GET /v1/operations/events": [event({ run_status: "shoot_stopped" })],
    "GET /v1/audit": { entries: [], next_before: null },
    "GET /v1/audit/verify": { state: "empty", entries: 0, seal_id: "1a2b", problems: [], notes: [] },
    ...over,
  });
  render(<AuditPage />);
  return server;
}

const entries = async () => within(await screen.findByRole("list", { name: "Audit entries" })).getAllByRole("listitem");

afterEach(() => vi.restoreAllMocks());

describe("Activity log", () => {
  it("puts productions, alerts and changes in one list, newest first", async () => {
    show();
    const [change, high, medium, low, film] = await entries();
    expect(change).toHaveTextContent('The "Red" Boat');
    expect(change).toHaveTextContent("Draft → In Production · run: Shoot Stopped");
    expect(within(change).getByRole("link", { name: "Open production" })).toHaveAttribute(
      "href",
      "/productions/detail?id=prod-1",
    );
    expect(within(high).getByLabelText("Critical")).toBeVisible();
    expect(within(medium).getByLabelText("Warning")).toBeVisible();
    expect(within(low).getByLabelText("Info")).toBeVisible();
    expect(film).toHaveTextContent("Now Ready to screen");
  });

  it("filters by kind and by words", async () => {
    show();
    await entries();
    await userEvent.click(screen.getByRole("button", { name: "Alerts" }));
    expect(await entries()).toHaveLength(3);
    await userEvent.type(screen.getByLabelText("Search audit log"), "medium");
    expect(await entries()).toHaveLength(1);
    await userEvent.type(screen.getByLabelText("Search audit log"), "zzz");
    expect(screen.getByText("No entries match these filters")).toBeVisible();
    expect(screen.getByRole("button", { name: "CSV" })).toBeDisabled();
  });

  it("pages through a long log", async () => {
    show({
      "GET /v1/operations/alerts": Array.from({ length: 35 }, (_, n) => alert("low", `a${n}`)),
    });
    expect(await entries()).toHaveLength(30);
    expect(screen.getByText("Showing 1–30 of 37 entries")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Next →" }));
    expect(await entries()).toHaveLength(7);
    expect(screen.getByRole("button", { name: "Next →" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "← Prev" }));
    expect(screen.getByText("Page 1 of 2")).toBeVisible();
  });

  it("goes on to older entries at the end", async () => {
    const at = (n: number) => new Date(Date.UTC(2026, 11, 22, 0, -n)).toISOString();
    show({
      "GET /v1/productions": { productions: [] },
      "GET /v1/operations/alerts": [],
      "GET /v1/operations/events": ({ query }) =>
        query.get("cursor") === "next"
          ? [event({ production_id: "oldest", title: "The first film", ts: at(200) })]
          : Array.from({ length: 100 }, (_, n) =>
              event({ production_id: `p${n}`, title: `Film ${n}`, ts: at(n), cursor: n === 99 ? "next" : "other" }),
            ),
    });
    await entries();
    expect(screen.queryByRole("button", { name: "Load older entries" })).toBeNull();
    for (let page = 1; page < 4; page += 1) await userEvent.click(screen.getByRole("button", { name: "Next →" }));
    await userEvent.click(screen.getByRole("button", { name: "Load older entries" }));
    expect(await screen.findByText("The first film")).toBeVisible();
    expect(screen.getByText("Showing 91–101 of 101 entries")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Load older entries" })).toBeNull();
  });

  it("says when a part is missing, and when everything is", async () => {
    const server = show({ "GET /v1/operations/alerts": () => refuse(500, null) });
    expect(screen.getByRole("list", { name: "Loading audit entries" })).toBeVisible();
    expect(await screen.findByText(/These could not be loaded: alerts/)).toBeVisible();
    server.set("GET /v1/productions", () => refuse(500, null));
    server.set("GET /v1/operations/events", () => refuse(500, null));
    await userEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Nothing could be loaded. Start the studio");
    expect(screen.getByText("No audit entries yet")).toBeVisible();
  });

  it("exports what is shown, in files a spreadsheet can read", async () => {
    const files: Array<{ name: string; blob: Blob }> = [];
    let blob: Blob;
    vi.stubGlobal(
      "URL",
      Object.assign(URL, { createObjectURL: (made: Blob) => ((blob = made), "blob:x"), revokeObjectURL: () => undefined }),
    );
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      files.push({ name: this.download, blob });
    });
    show();
    await entries();
    await userEvent.click(screen.getByRole("button", { name: "Productions" }));
    await userEvent.click(screen.getByRole("button", { name: "CSV" }));
    await userEvent.click(screen.getByRole("button", { name: "JSON" }));
    await waitFor(() => expect(files).toHaveLength(2));
    expect(files[0].name).toMatch(/^audit-log-\d{4}-\d\d-\d\d\.csv$/);
    expect(await files[0].blob.text()).toBe(
      "timestamp,category,severity,title,detail,source\n" +
        `"${AT}","production","warning","Production: The ""Red"" Boat","Now Ready to screen","studio"`,
    );
    expect(files[1].name).toMatch(/\.json$/);
    expect(JSON.parse(await files[1].blob.text())).toMatchObject([{ productionId: "prod-1" }]);
  });
});

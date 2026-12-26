import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { DialogProvider } from "../../components/dialog-provider";
import { production, productionList } from "../../lib/test/fixtures";
import { later, refuse, serve } from "../../lib/test/gateway";
import { push } from "../../lib/test/navigation";
import ProductionsPage from "./page";

const spend = (over: object = {}) => ({
  period: "2026-12",
  settled_usd: 30,
  reserved_usd: 4.5,
  open_jobs: 1,
  monthly_cap_usd: null,
  remaining_usd: null,
  ...over,
});

describe("Productions", () => {
  it("lists every production with its status, cost and link", async () => {
    serve({
      "GET /v1/productions": {
        productions: [
          production({ title: "Paper Boat" }),
          production({
            production_id: "p&2",
            title: "Red Sky",
            status: "in_production",
            cost_actual_usd: 3,
            cost_cap_usd: 20,
          }),
        ],
      },
      "GET /v1/studio/spend": spend(),
    });
    render(<ProductionsPage />);
    const list = await screen.findByRole("list", { name: "Productions" });
    const [boat, sky] = await within(list).findAllByRole("listitem");
    expect(boat).toHaveTextContent("Brief in progress");
    expect(boat).toHaveTextContent("$0.00, no cap yet");
    expect(sky).toHaveTextContent("In production");
    expect(sky).toHaveTextContent("$3.00 of $20.00");
    expect(within(sky).getByRole("link", { name: "Red Sky" })).toHaveAttribute(
      "href",
      "/productions/detail?id=p%262",
    );
    expect(screen.getByRole("heading", { name: "Spend this month (2026-12)" })).toBeVisible();
    expect(screen.getByText("None set")).toBeVisible();
  });

  it("shows what is left of the monthly cap", async () => {
    serve({
      "GET /v1/productions": { productions: [] },
      "GET /v1/studio/spend": spend({ monthly_cap_usd: 30, remaining_usd: 0 }),
    });
    render(<ProductionsPage />);
    expect(await screen.findByText("$0.00 left")).toBeVisible();
  });

  it("says it is loading, then that there are none yet", async () => {
    const list = later<object>();
    serve({ "GET /v1/productions": () => list.promise });
    render(<ProductionsPage />);
    expect(screen.getByText("Loading productions...")).toBeVisible();
    list.answer({ productions: [] });
    expect(await screen.findByText("No productions yet")).toBeVisible();
    expect(screen.queryByText(/Spend this month/)).not.toBeInTheDocument();
  });

  it("shows why the list is missing, with a way to Settings for a sign-in problem", async () => {
    serve({ "GET /v1/productions": () => refuse(401, "Operator authentication required.") });
    render(<ProductionsPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Productions are unavailable");
    expect(screen.queryByText("No productions yet")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open Settings" }));
    expect(push).toHaveBeenCalledWith("/settings");
  });

  it("grows by a page at a time, and finds the oldest by its title", async () => {
    const films = Array.from({ length: 301 }, (_, n) => production({ production_id: `p${n}`, title: `Film ${n}` }));
    serve({ "GET /v1/productions": productionList(films) });
    render(<ProductionsPage />);
    expect(await screen.findByText("Showing 50 of 301")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Show more" }));
    expect(await screen.findByText("Showing 100 of 301")).toBeVisible();
    expect(screen.getByRole("link", { name: "Film 99" })).toBeVisible();

    await userEvent.type(screen.getByRole("searchbox", { name: "Search productions" }), "film 300");
    expect(await screen.findByText("1 production")).toBeVisible();
    expect(screen.getByRole("link", { name: "Film 300" })).toHaveAttribute("href", "/productions/detail?id=p300");
    await userEvent.selectOptions(screen.getByLabelText("Status"), "Delivered");
    expect(await screen.findByText("No production matches")).toBeVisible();
  });

  it("asks the server for short entries, and not for every letter typed", async () => {
    const asked: string[] = [];
    serve({
      "GET /v1/productions": ({ query }) => {
        asked.push(query.toString());
        return productionList([production()])({ query });
      },
    });
    render(<ProductionsPage />);
    await userEvent.type(await screen.findByRole("searchbox"), "paper");
    await waitFor(() => expect(asked.at(-1)).toBe("summary=true&limit=50&q=paper"));
    expect(asked.length).toBeLessThan(5);
  });
});

describe("Trash", () => {
  const trashed = (over: object = {}) => ({
    ...production({ production_id: "gone", title: "Old Boat", cost_actual_usd: 4 }),
    deleted_at: "2026-12-20T10:00:00Z",
    removed_after: "2027-01-19T10:00:00Z",
    days_left: 24,
    ...over,
  });

  async function open(films: ReturnType<typeof trashed>[], routes: Parameters<typeof serve>[0] = {}) {
    const server = serve({ "GET /v1/productions": productionList([], films), ...routes });
    render(<ProductionsPage />, { wrapper: DialogProvider });
    await userEvent.click(screen.getByRole("button", { name: "Trash" }));
    return server;
  }

  it("says how long each one can still be put back", async () => {
    await open([trashed(), trashed({ production_id: "b", title: "B", days_left: 1 }), trashed({ production_id: "c", title: "C", days_left: null })]);
    const rows = within(await screen.findByRole("list", { name: "Trash" })).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("24 days left");
    expect(rows[0]).toHaveTextContent("$4.00");
    expect(rows[1]).toHaveTextContent("1 day left");
    expect(rows[2]).toHaveTextContent("Kept until you delete it");
  });

  it("puts one back", async () => {
    const server = await open([trashed()], { "POST /v1/productions/gone/restore": () => {
      server.set("GET /v1/productions", productionList([], []));
      return production({ production_id: "gone" });
    } });
    await userEvent.click(await screen.findByRole("button", { name: "Undo: put Old Boat back" }));
    expect(await screen.findByText('"Old Boat" is back in Productions.')).toBeVisible();
    expect(screen.getByRole("link", { name: "Open it" })).toHaveAttribute("href", "/productions/detail?id=gone");
    expect(await screen.findByText("The trash is empty")).toBeVisible();
  });

  it("deletes for good only after the person agrees, and says when that failed", async () => {
    const server = await open([trashed()], { "POST /v1/productions/gone/delete-for-good": { deleted: true } });
    const button = await screen.findByRole("button", { name: "Delete Old Boat for good" });
    await userEvent.click(button);
    expect(screen.getByRole("dialog")).toHaveTextContent("backups you made earlier still hold it");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(server.sent("POST /v1/productions/gone/delete-for-good")).toEqual([]);

    server.set("POST /v1/productions/gone/delete-for-good", () => refuse(500, "The database is full"));
    await userEvent.click(button);
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete for good" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The database is full");
    server.set("POST /v1/productions/gone/delete-for-good", { deleted: true });
    await userEvent.click(button);
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete for good" }));
    expect(await screen.findByText('"Old Boat" was deleted for good.')).toBeVisible();
  });
});

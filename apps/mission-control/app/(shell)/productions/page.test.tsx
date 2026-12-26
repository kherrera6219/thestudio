import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { production } from "../../lib/test/fixtures";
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
});

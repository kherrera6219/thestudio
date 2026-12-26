import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { health, production, productionList } from "../lib/test/fixtures";
import { later, refuse, serve, unreachable } from "../lib/test/gateway";
import { push } from "../lib/test/navigation";
import HomePage from "./page";

const SPEND = {
  period: "2026-12",
  settled_usd: 12.5,
  reserved_usd: 0,
  open_jobs: 0,
  monthly_cap_usd: 100,
  remaining_usd: 87.5,
};

function studio(over: Parameters<typeof serve>[0] = {}) {
  return serve({
    "GET /v1/productions": { productions: [] },
    "GET /v1/studio/spend": SPEND,
    "GET /health": health(),
    "GET /readyz": { ready: true },
    ...over,
  });
}

/** The number on one of the count cards. */
function count(label: string): string | null {
  const card = within(screen.getByLabelText("Production counts")).getByRole("heading", { name: label });
  return card.closest("article")?.querySelector("p")?.textContent ?? null;
}

describe("Home", () => {
  it("says there is nothing to screen, and that the services are up", async () => {
    studio();
    render(<HomePage />);
    expect(await screen.findByText("This month: $12.50 spent of a $100.00 cap.")).toBeVisible();
    expect(screen.getByText("Nothing to screen")).toBeVisible();
    expect(screen.getByRole("status", { name: "Ready" })).toBeVisible();
    expect(screen.getAllByRole("status", { name: "Healthy" })).toHaveLength(2);
  });

  it("counts productions by stage and offers the cuts that wait for the person", async () => {
    studio({
      "GET /v1/productions": productionList([
        production({ production_id: "a", title: "In talks" }),
        production({ production_id: "b", status: "brief_locked" }),
        production({ production_id: "c", status: "in_production" }),
        production({ production_id: "d e", title: "Cut to watch", status: "in_review" }),
        production({ production_id: "f", status: "delivered" }),
      ]),
    });
    render(<HomePage />);
    const link = await screen.findByRole("link", { name: "Cut to watch" });
    expect(link).toHaveAttribute("href", "/productions/detail?id=d%20e");
    expect(screen.getByRole("link", { name: "Screen it" })).toHaveAttribute("href", "/screening");
    expect([count("Briefing"), count("In production"), count("Ready to screen"), count("Delivered")]).toEqual([
      "2",
      "1",
      "1",
      "1",
    ]);
    expect(screen.queryByText("In talks")).not.toBeInTheDocument();
  });

  it("counts all productions, not only the ones on the first page", async () => {
    studio({
      "GET /v1/productions": productionList(
        Array.from({ length: 301 }, (_, n) =>
          production({ production_id: `p${n}`, title: `Film ${n}`, status: n < 60 ? "in_review" : "delivered" }),
        ),
      ),
    });
    render(<HomePage />);
    expect(await screen.findByRole("link", { name: "Film 0" })).toBeVisible();
    expect([count("Productions"), count("Ready to screen"), count("Delivered")]).toEqual(["301", "60", "241"]);
    expect(screen.getByText(/The newest 50 of 60/)).toBeVisible();
    expect(screen.getByRole("link", { name: "See them all" })).toHaveAttribute("href", "/screening");
  });

  it("shows no numbers while they load", async () => {
    const list = later<object>();
    studio({ "GET /v1/productions": () => list.promise });
    render(<HomePage />);
    expect(count("Delivered")).toBeNull();
    list.answer({ productions: [], total: 0, status_counts: { delivered: 0 } });
    await waitFor(() => expect(count("Delivered")).toBe("0"));
  });

  it("points to Settings when the gateway does not answer, without making up zeros", async () => {
    studio({ "GET /v1/productions": unreachable, "GET /health": unreachable, "GET /readyz": unreachable });
    render(<HomePage />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The studio is unavailable");
    expect(within(alert).getByRole("link", { name: "Open Settings" })).toHaveAttribute("href", "/settings");
    expect(count("Delivered")).toBe("-");
  });

  it("names the service that is down", async () => {
    studio({
      "GET /health": health({ redis_healthy: false }),
      "GET /readyz": () => refuse(503, "Database is starting"),
      "GET /v1/studio/spend": () => refuse(500, null),
    });
    render(<HomePage />);
    expect(await screen.findByRole("status", { name: "Database is starting" })).toBeVisible();
    expect(screen.getByRole("status", { name: "Unavailable" })).toBeVisible();
    expect(screen.queryByText(/This month/)).not.toBeInTheDocument();
  });
});

describe("starting a production", () => {
  const box = () => screen.getByRole("textbox", { name: "What do you want to make?" });

  it("makes one from the idea and opens its conversation", async () => {
    const server = studio({ "POST /v1/productions": production({ production_id: "new 1" }) });
    render(<HomePage />);
    const start = screen.getByRole("button", { name: "Start with the Producer" });
    expect(start).toBeDisabled();
    await userEvent.type(box(), "a fox learns to paint. It is winter.{Enter}");
    await waitFor(() => expect(push).toHaveBeenCalledWith("/productions/detail?id=new%201"));
    expect(server.sent("POST /v1/productions")).toEqual([{ title: "A fox learns to paint" }]);
    expect(window.sessionStorage.getItem("studio-idea:new 1")).toBe("a fox learns to paint. It is winter.");
  });

  it("fills the box from a starter idea, and keeps the words when it fails", async () => {
    const answer = later<unknown>();
    studio({ "POST /v1/productions": () => answer.promise });
    render(<HomePage />);
    const starter = screen.getByRole("button", { name: /paper boat crosses a rainy city/ });
    await userEvent.click(starter);
    await userEvent.click(screen.getByRole("button", { name: "Start with the Producer" }));
    expect(screen.getByRole("button", { name: "Starting..." })).toBeDisabled();
    answer.answer(refuse(500, "The database is full"));
    expect(await screen.findByRole("alert")).toHaveTextContent("The database is full");
    expect(box()).toHaveValue(starter.textContent);
    expect(push).not.toHaveBeenCalled();
  });

  it("offers Settings when the runtime does not accept the operator", async () => {
    studio({ "POST /v1/productions": () => refuse(401, "Operator authentication required.") });
    render(<HomePage />);
    await userEvent.type(box(), "An idea{Enter}");
    // The words change for the person, and the way out must still be there.
    expect(await screen.findByRole("alert")).toHaveTextContent("the local runtime rejected the request");
    await userEvent.click(screen.getByRole("button", { name: "Open Settings" }));
    expect(push).toHaveBeenCalledWith("/settings");
  });
});

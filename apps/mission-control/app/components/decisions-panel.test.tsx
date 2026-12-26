import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { production, productionList } from "../lib/test/fixtures";
import { later, refuse, serve } from "../lib/test/gateway";
import { DecisionsPanel } from "./decisions-panel";

const entry = (seq: number, over: object = {}) => ({
  seq,
  at: "2026-12-26T10:00:00Z",
  actor: "console key",
  key_id: "1a2b3c4d5e6f",
  action: "brief_locked",
  production_id: "prod-1",
  detail: { title: "Paper Boat", cap_usd: 6, estimate_usd: 4.2 },
  ...over,
});
const whole = { state: "verified", entries: 2, seal_id: "1a2b-3c4d-5e6f-7a8b", problems: [], notes: [] };

function show(over: Parameters<typeof serve>[0] = {}) {
  const server = serve({
    "GET /v1/productions": productionList([production(), production({ production_id: "prod-2", title: "Storm" })]),
    "GET /v1/audit": { entries: [entry(2)], next_before: null },
    "GET /v1/audit/verify": whole,
    ...over,
  });
  render(<DecisionsPanel />);
  return server;
}

const listed = async () =>
  within(await screen.findByRole("list", { name: "Decisions" }))
    .getAllByRole("listitem")
    .map((item) => item.textContent);

afterEach(() => vi.restoreAllMocks());

describe("DecisionsPanel", () => {
  it("says in words who approved what, and that the log is whole", async () => {
    show();
    const [first] = await listed();
    expect(first).toContain("Brief locked with a $6.00 cap, by the console key");
    expect(first).toContain("Paper Boat · Estimate $4.20 · Entry 2");
    expect(first).not.toContain("1a2b3c4d5e6f");
    expect(screen.getByRole("link", { name: "Paper Boat" })).toHaveAttribute("href", "/productions/detail?id=prod-1");
    expect(screen.getByText("Verified")).toBeVisible();
    expect(screen.getByText(/none is missing. Seal 1a2b-3c4d-5e6f-7a8b/)).toBeVisible();
    expect(screen.getByText(/not which person/)).toBeVisible();
  });

  it("raises the alarm when the log was changed", async () => {
    show({ "GET /v1/audit/verify": { ...whole, state: "not_verified", problems: ["entry 3 was changed"] } });
    const alarm = await screen.findByRole("alert");
    expect(alarm).toHaveTextContent("Not verified");
    expect(alarm).toHaveTextContent("entry 3 was changed");
    expect(screen.queryByText("Verified")).toBeNull();
  });

  it("shows one production, and only the newest choice", async () => {
    const slow = later<object>();
    show({
      "GET /v1/audit": ({ query }) => {
        const film = query.get("production_id");
        if (film === "prod-1") return slow.promise;
        return { entries: film ? [entry(9, { production_id: film, detail: { title: "Storm" } })] : [], next_before: null };
      },
    });
    expect(await screen.findByText("No decisions here yet")).toBeVisible();
    const choice = screen.getByLabelText("Production");
    await within(choice).findByRole("option", { name: "Storm" });
    await userEvent.selectOptions(choice, "Paper Boat");
    await userEvent.selectOptions(choice, "Storm");
    expect((await listed())[0]).toContain("Entry 9");
    slow.answer({ entries: [entry(1)], next_before: null });
    await waitFor(() => expect(screen.getByRole("button", { name: "Check again" })).toBeEnabled());
    expect((await listed())[0]).toContain("Entry 9");
  });

  it("finds a production that is not in the first list, and keeps the choice", async () => {
    const films = Array.from({ length: 60 }, (_, n) => production({ production_id: `p${n}`, title: `Film ${n}` }));
    const server = show({ "GET /v1/productions": productionList(films) });
    const choice = await screen.findByLabelText("Production");
    const find = await screen.findByRole("searchbox", { name: "Find a production in the list" });
    expect(within(choice).queryByRole("option", { name: "Film 59" })).toBeNull();
    await userEvent.type(find, "film 59");
    await within(choice).findByRole("option", { name: "Film 59" });
    await userEvent.selectOptions(choice, "Film 59");
    await userEvent.clear(find);
    await within(choice).findByRole("option", { name: "Film 0" });
    expect(choice).toHaveDisplayValue("Film 59");
    expect(server.sent("GET /v1/audit")).toHaveLength(2);
  });

  it("goes back in time, and marks what a backup brought", async () => {
    show({
      "GET /v1/audit": ({ query }) =>
        query.get("before") === "5"
          ? { entries: [entry(4, { action: "carried_over", detail: { entry: entry(1, { actor: "admin key" }) } })], next_before: null }
          : { entries: [entry(5)], next_before: 5 },
    });
    await userEvent.click(await screen.findByRole("button", { name: "Show older" }));
    await waitFor(async () => expect(await listed()).toHaveLength(2));
    const [, old] = await listed();
    expect(old).toContain("by the admin key");
    expect(old).toContain("Entry 4, from a restored backup");
    expect(screen.queryByRole("button", { name: "Show older" })).toBeNull();
  });

  it("saves the signed log exactly as it came", async () => {
    let saved: Blob | undefined;
    vi.stubGlobal(
      "URL",
      Object.assign(URL, { createObjectURL: (made: Blob) => ((saved = made), "blob:x"), revokeObjectURL: () => undefined }),
    );
    let name = "";
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      name = this.download;
    });
    const server = show({ "GET /v1/audit/export": { type: "header" } });
    await listed();
    await userEvent.click(screen.getByRole("button", { name: "Export signed log" }));
    await waitFor(() => expect(saved).toBeDefined());
    expect(await saved?.text()).toBe('{"type":"header"}');
    expect(name).toMatch(/^thestudio-activity-log-\d{4}-\d\d-\d\d\.jsonl$/);

    server.set("GET /v1/audit/export", () => refuse(502, "orchestrator request failed"));
    await userEvent.click(screen.getByRole("button", { name: "Export signed log" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("orchestrator request failed");
  });

  it("says why it cannot be read, and never that it is fine", async () => {
    const server = show({ "GET /v1/audit/verify": () => refuse(503, "the database is away") });
    expect(await screen.findByRole("alert")).toHaveTextContent("the database is away");
    expect(screen.queryByText("Verified")).toBeNull();
    server.set("GET /v1/audit/verify", { ...whole, notes: ["the seal was renewed"] });
    await userEvent.click(screen.getByRole("button", { name: "Check again" }));
    expect(await screen.findByText(/Note: the seal was renewed/)).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

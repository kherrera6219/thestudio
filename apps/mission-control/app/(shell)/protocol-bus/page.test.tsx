import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { FakeEventSource, streamEvents } from "../../lib/test/event-source";
import { summary } from "../../lib/test/fixtures";
import { refuse, serve } from "../../lib/test/gateway";
import type { OperationsSummary } from "../../lib/types";
import ProtocolBusPage from "./page";

const event = (id: string, state: string, over: object = {}) => ({
  production_id: id,
  title: `Film ${id}`,
  previous_state: null,
  new_state: state,
  event_type: `PRODUCTION_${state}`,
  ts: new Date().toISOString(),
  ...over,
});

const lane = {
  messages_queued_total: 11,
  dlq_writes_total: 22,
  messages_deduplicated_total: 33,
  messages_replayed_total: 44,
  dlq_depth: null,
};
const activity: OperationsSummary["lane_activity"] = { generated_at: "", redis_ready: true, lanes: { alpha: lane } };

function show(events: object = [], routes: Parameters<typeof serve>[0] = {}) {
  const server = serve({
    "GET /v1/operations/summary": summary({ lane_activity: activity }),
    "GET /v1/operations/events": events,
    ...routes,
  });
  render(<ProtocolBusPage />);
  return server;
}

const table = () => screen.getByRole("table", { name: /Production events/ });
const films = () =>
  within(table())
    .queryAllByRole("button")
    .map((button) => within(button.closest("tr")!).getAllByRole("cell").at(-1)?.textContent?.trim());

const message = () => within(screen.getByRole("heading", { name: "The message" }).closest<HTMLElement>(".panel")!);

afterEach(() => vi.restoreAllMocks());

describe("lane activity", () => {
  it("shows the bus's own counts", async () => {
    show();
    const alpha = await screen.findByRole("row", { name: "Orders 11 22 33 44 —" });
    expect(alpha).toBeVisible();
    expect(screen.getByRole("row", { name: "Traffic — — — — —" })).toBeVisible();
  });

  it("says when the counts can't be read", async () => {
    show([], { "GET /v1/operations/summary": () => refuse(503, "Bus is down") });
    expect(await screen.findByText(/Bus is down/)).toBeVisible();
    expect(screen.getByText("Unavailable")).toBeVisible();
  });
});

describe("production events", () => {
  const all = [
    event("a", "IN_PRODUCTION"),
    event("b", "IN_REVIEW"),
    event("c", "CANCELLED"),
    event("d", "DELIVERED"),
    event("e", "DRAFT", { run_status: "shoot_stopped" }),
  ];

  it("labels each change with its lane, and filters by lane and words", async () => {
    show(all);
    await waitFor(() => expect(films()).toHaveLength(5));
    for (const name of [/Work.*Film a/, /Reviews.*Film b/, /Your decisions.*Film c/, /Knowledge.*Film d/, /Orders.*High Film e/]) {
      expect(screen.getByRole("row", { name })).toBeVisible();
    }
    expect(table()).not.toHaveTextContent(/ALPHA|orchestrator|PRODUCTION_/);
    await userEvent.selectOptions(screen.getByLabelText("Kind of message"), "DELTA");
    expect(films()).toEqual(["Film b"]);
    await userEvent.selectOptions(screen.getByLabelText("Kind of message"), "ALL");
    await userEvent.type(screen.getByLabelText("Search"), "status.delivered");
    expect(films()).toEqual(["Film d"]);
    await userEvent.type(screen.getByLabelText("Search"), "zzz");
    expect(screen.getByText("No events match the current filters")).toBeVisible();
  });

  it("opens the message with a click or the keyboard", async () => {
    show([event("a", "DELIVERED")]);
    const row = await screen.findByRole("button", { name: /Film a/ });
    await userEvent.click(row);
    expect(message().getByText("Production delivered")).toBeVisible();
    expect(screen.getByText(/"new_state": "DELIVERED"/)).not.toBeVisible();
    await userEvent.click(screen.getByText("The message as it was sent"));
    expect(screen.getByText(/"new_state": "DELIVERED"/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByText(/"new_state"/)).not.toBeInTheDocument();
    row.focus();
    await userEvent.keyboard("{Enter}");
    expect(message().getByText("Production delivered")).toBeVisible();
  });

  it("says when the events can't be read", async () => {
    show(() => refuse(401, "Operator authentication required."));
    expect(await screen.findByRole("alert")).toHaveTextContent("Protocol bus events are unavailable");
    expect(screen.getByRole("button", { name: "Open Settings" })).toBeVisible();
    expect(screen.getByText("No stream data while runtime is offline")).toBeVisible();
    expect(screen.getByRole("button", { name: "Export JSON" })).toBeDisabled();
  });

  it("exports what is shown", async () => {
    const names: string[] = [];
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => undefined }));
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      names.push(this.download);
    });
    show([event("a", "DELIVERED")]);
    await screen.findByRole("button", { name: /Film a/ });
    await userEvent.click(screen.getByRole("button", { name: "Export JSON" }));
    expect(names).toEqual([expect.stringMatching(/^protocol-bus-[\d-]+\.json$/)]);
  });

  it("shows a long table a window at a time", async () => {
    show(Array.from({ length: 100 }, (_, n) => event(`${n}`, "DRAFT", { ts: new Date(Date.now() - n * 1000).toISOString() })));
    expect(await screen.findByRole("button", { name: /Film 0$/ })).toBeVisible();
    expect(screen.queryByRole("button", { name: /Film 90$/ })).not.toBeInTheDocument();
    fireEvent.scroll(table().parentElement!, { target: { scrollTop: 90 * 44 } });
    expect(await screen.findByRole("button", { name: /Film 90$/ })).toBeVisible();
  });
});

describe("live updates", () => {
  it("adds messages from the stream, and hides heartbeats until asked", async () => {
    streamEvents();
    show();
    const stream = FakeEventSource.last;
    act(() => stream.onopen?.());
    expect(screen.getByText("Live")).toBeVisible();
    await screen.findByText(/0 events/);
    // One read of the list follows the first message; let the messages outlive it.
    const now = vi.spyOn(Date, "now").mockReturnValue(100);
    await act(async () => {
      stream.send({ event_type: "AGENT_HEARTBEAT" });
      stream.send({ stream_id: "2-0", event_type: "PRODUCTION_DELIVERED", mission_id: "m9", state: "failed" });
      stream.send({ stream_id: "3-0", event_type: " " });
      stream.sendRaw("nonsense");
    });
    now.mockRestore();
    expect(films()).toEqual(["A production"]);
    expect(screen.getByRole("row", { name: /Production delivered High A production/ })).toBeVisible();
    await userEvent.click(screen.getByRole("checkbox", { name: "Show agent heartbeats" }));
    expect(films()).toContain("The studio");
  });

  it("asks every two seconds without a stream, and not at all while paused", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const server = show();
    expect(screen.getByText("Live, checking every 2 s")).toBeVisible();
    const asked = () => server.sent("GET /v1/operations/events").length;
    const before = asked();
    await act(() => vi.advanceTimersByTimeAsync(4_000));
    expect(asked()).toBe(before + 2);
    await user.click(screen.getByRole("button", { name: "Pause" }));
    expect(screen.getByText("Paused")).toBeVisible();
    const paused = asked();
    await act(() => vi.advanceTimersByTimeAsync(4_000));
    expect(asked()).toBe(paused);
    await user.click(screen.getByRole("button", { name: "Refresh" }));
    expect(asked()).toBe(paused + 1);
    // The Space shortcut resumes it.
    act(() => void window.dispatchEvent(new CustomEvent("protocol-bus-toggle-live")));
    expect(screen.getByRole("button", { name: "Pause" })).toBeVisible();
  });

  it("falls back to asking when the stream breaks", async () => {
    streamEvents();
    show();
    const stream = FakeEventSource.last;
    act(() => stream.onerror?.());
    act(() => stream.onopen?.());
    act(() => stream.onerror?.());
    expect(stream.close).toHaveBeenCalled();
    expect(screen.getByText("Live, checking every 2 s")).toBeVisible();
    expect(await screen.findByText(/Lost connections: 2/)).toBeVisible();
  });
});

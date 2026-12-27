import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { FakeEventSource, streamEvents } from "../../lib/test/event-source";
import { agent, crew } from "../../lib/test/fixtures";
import { later, refuse, serve } from "../../lib/test/gateway";
import AgentsPage from "./page";

const director = agent("STUDIO-02", "Director", { state: "RUNNING", workload_pct: 90, active_production_ids: ["prod-1"] });
const camera = agent("STUDIO-14", "Camera", {
  tier: "specialist",
  pod: "camera",
  runs_as: "shared",
  done_by: "Director",
  model_tier: "advanced",
});
const wrangler = agent("STUDIO-34", "Wrangler", {
  tier: "specialist",
  pod: "camera",
  state: "ERROR",
  runs_as: "step",
  specialties: [],
  online: false,
  online_in_build_pr: 12,
});

function show(answer: Parameters<typeof serve>[0][string] = crew([director, camera, wrangler])) {
  const server = serve({ "GET /v1/operations/agents": answer });
  render(<AgentsPage />);
  return server;
}

const names = () =>
  within(screen.getByRole("table"))
    .queryAllByRole("button")
    .map((button) => button.querySelector("strong")?.textContent);

describe("Crew", () => {
  it("says it is loading, then shows who is on the crew and what they do", async () => {
    const answer = later<object>();
    show(() => answer.promise);
    expect(screen.getByText("Loading studio workload summary...")).toBeVisible();
    answer.answer(crew([director, camera, wrangler]));
    expect(await screen.findByRole("button", { name: /Director/ })).toBeVisible();
    expect(names()).toEqual(["Director", "Camera", "Wrangler"]);
    expect(screen.getByText("Specialist, advanced model")).toBeVisible();
    expect(screen.getByText("Planned (build-out PR 12)")).toBeVisible();
    expect(screen.getByText("Done by the Director")).toBeVisible();
    expect(screen.getByText("2 roles")).toBeVisible();
    expect(screen.queryByText(/Database is unavailable/)).not.toBeInTheDocument();
  });

  it("filters by who is working, tier, department and state", async () => {
    show();
    await screen.findByRole("button", { name: /Director/ });
    await userEvent.click(screen.getByRole("button", { name: "Working now" }));
    expect(names()).toEqual(["Director"]);
    await userEvent.click(screen.getByRole("button", { name: "All roles" }));
    await userEvent.selectOptions(screen.getByLabelText("Tier"), "specialist");
    await userEvent.selectOptions(screen.getByLabelText("Department"), "camera");
    await userEvent.selectOptions(screen.getByLabelText("State"), "ERROR");
    expect(names()).toEqual(["Wrangler"]);
    expect(screen.getByText(/1 of 3 agents match the filters/)).toBeVisible();
    await userEvent.selectOptions(screen.getByLabelText("Department"), "story");
    expect(screen.getByText("No agents match these filters")).toBeVisible();
  });

  it("shows why the crew can't be listed", async () => {
    show(() => refuse(503, "Starting up"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Agent telemetry is unavailableStarting up");
    expect(screen.getByText("No runtime agents available")).toBeVisible();
    expect(screen.queryByRole("heading", { name: "Services" })).not.toBeInTheDocument();
  });

  it("warns about each service that is down", async () => {
    show(
      crew([], {
        pod_counts: {},
        runtime: { redis_ready: false, db_ready: false, protocol_ready: false, consumer_running: false },
      }),
    );
    const alert = await screen.findByRole("alert");
    for (const words of ["message bus listener", "Message checks", "Redis is unavailable", "Database is unavailable"]) {
      expect(alert).toHaveTextContent(words);
    }
    expect(screen.getByText("The roster is currently unavailable.")).toBeVisible();
  });
});

describe("one role", () => {
  it("shows its persona, and its log by level", async () => {
    show();
    await userEvent.click(await screen.findByRole("button", { name: /Director/ }));
    const detail = within(screen.getByRole("heading", { name: "Agent Detail - STUDIO-02" }).closest<HTMLElement>(".panel")!);
    expect(detail.getByText("These are the instructions its AI model gets on every call.")).toBeVisible();
    expect(detail.getByText("Serve the story.")).toBeVisible();
    expect(detail.getByText("music video:")).toBeVisible();
    expect(detail.getByRole("link", { name: "On directing" })).toHaveAttribute("href", "https://example.com/directing");
    // 90% workload is a warning.
    await userEvent.click(detail.getByRole("button", { name: "Warning" }));
    expect(detail.getAllByText("state=RUNNING queue=0 workload=90%")[0]).toBeVisible();
    await userEvent.click(detail.getByRole("button", { name: "Error" }));
    expect(detail.getByText("Working on: prod-1")).toBeVisible();
    await userEvent.click(detail.getByRole("button", { name: "Info" }));
    await userEvent.click(detail.getByRole("button", { name: "All" }));
    await userEvent.click(detail.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("heading", { name: /Agent Detail/ })).not.toBeInTheDocument();
  });

  it.each([
    ["Camera", "The Director does this work, and its AI model gets this role's methods too."],
    ["Wrangler", "This role runs as a fixed studio step, so no AI model reads this persona today."],
  ])("says how %s's job gets done", async (name, words) => {
    show();
    await userEvent.click(await screen.findByRole("button", { name: new RegExp(`^${name}`) }));
    expect(screen.getByText(words)).toBeVisible();
  });
});

describe("live updates", () => {
  it("adds messages from the stream to the role's log", async () => {
    streamEvents();
    show();
    await userEvent.click(await screen.findByRole("button", { name: /Director/ }));
    const stream = FakeEventSource.last;
    act(() => stream.onopen?.());
    expect(screen.getByRole("status", { name: "stream" })).toBeVisible();
    await act(async () => {
      stream.send({ event_type: "agent_failed", payload: { agent_id: "STUDIO-02", message: "Model timed out" } });
      stream.send({ stream_id: "2-0", event_type: "AGENT_PAUSED", payload: { assigned_agent_id: "STUDIO-02" } });
      stream.send({ stream_id: "3-0", event_type: "OTHER" });
      stream.sendRaw("not json");
    });
    await userEvent.click(screen.getByRole("button", { name: "Error" }));
    expect(await screen.findByText("Model timed out")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Warning" }));
    expect(screen.getByText("agent_paused observed via live state stream.")).toBeVisible();
    // Two role messages counted, the other two are not about the crew.
    expect(screen.getByText("Stream events").nextSibling).toHaveTextContent("2");
  });

  it("shows a long log a window at a time", async () => {
    streamEvents();
    show();
    await userEvent.click(await screen.findByRole("button", { name: /Director/ }));
    await act(async () => {
      for (let n = 0; n < 60; n += 1) {
        FakeEventSource.last.send({ stream_id: `${n}`, payload: { agent_id: "STUDIO-02", message: `Line ${n}` } });
      }
    });
    expect(screen.getByText("Line 59")).toBeVisible();
    expect(screen.queryByText("Line 10")).not.toBeInTheDocument();
    const log = screen.getByText("Line 59").closest("ul")!.parentElement!;
    fireEvent.scroll(log, { target: { scrollTop: 49 * 54 } });
    expect(await screen.findByText("Line 10")).toBeVisible();
    expect(screen.queryByText("Line 59")).not.toBeInTheDocument();
  });

  it("asks every two seconds when the stream breaks, and stops asking once it is back", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    streamEvents();
    const server = show();
    await screen.findByRole("button", { name: /Director/ });
    const stream = FakeEventSource.last;
    act(() => stream.onerror?.());
    expect(screen.getByRole("status", { name: "poll" })).toBeVisible();
    const before = server.sent("GET /v1/operations/agents").length;
    await act(() => vi.advanceTimersByTimeAsync(4_000));
    expect(server.sent("GET /v1/operations/agents").length).toBe(before + 2);
    act(() => stream.onopen?.());
    await act(() => vi.advanceTimersByTimeAsync(4_000));
    expect(server.sent("GET /v1/operations/agents").length).toBe(before + 2);
    act(() => stream.onerror?.());
    await waitFor(() => expect(stream.close).toHaveBeenCalled());
    expect(screen.getByRole("status", { name: "poll" })).toBeVisible();
  });
});

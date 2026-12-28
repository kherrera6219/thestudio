import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import * as clipboard from "../../lib/clipboard";
import { production } from "../../lib/test/fixtures";
import { serve } from "../../lib/test/gateway";
import { Publishing } from "./publishing";

const PATH = "/v1/productions/prod-1";
const ADVICE = {
  at: "2026-12-28T10:00:00Z",
  model: "gemini/test",
  wish: "",
  audience: "People who like small stories.",
  titles: [{ title: "The Boat That Would Not Sink", why: "It asks a question." }],
  posts: [
    { platform: "tiktok", name: "TikTok", description: "A paper boat.\nWould you follow it?", hashtags: ["#boat", "#rain"] },
  ],
  searches: ["paper boat story"],
  sources: [{ title: "Page", uri: "https://example.com" }],
  legal: { read: true, found: [] as { name: string; reason: string }[] },
};

const film = (publishing?: typeof ADVICE, over: Record<string, unknown> = {}) =>
  production({ status: "delivered", running_job: null, metadata: publishing ? { publishing } : {}, ...over });

function open(first: object) {
  const server = serve({ [`GET ${PATH}`]: first, [`POST ${PATH}/publishing`]: { status: "started" } });
  render(<Publishing productionId="prod-1" />);
  return server;
}

function clock() {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  return userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
}

afterEach(() => vi.useRealTimers());

describe("titles and hashtags", () => {
  it("asks for suggestions and copies them as they are posted", async () => {
    const user = clock();
    const copied = vi.spyOn(clipboard, "copyToClipboard").mockResolvedValue(true);
    const server = open(film());
    await user.click(await screen.findByRole("button", { name: /^Suggest titles and hashtags/ }));
    server.set(`GET ${PATH}`, film(ADVICE));
    await vi.advanceTimersByTimeAsync(3_100);
    const post = await screen.findByRole("region", { name: "TikTok" });
    expect(server.sent(`POST ${PATH}/publishing`)).toEqual([{ wish: "" }]);
    expect(screen.getByText(/The web was searched/)).toBeVisible();
    await user.click(within(post).getByRole("button", { name: /^Copy text and hashtags/ }));
    expect(copied).toHaveBeenLastCalledWith("A paper boat.\nWould you follow it?\n\n#boat #rain");
    expect(within(post).getByRole("button", { name: /^Copied/ })).toBeVisible();
    await user.click(screen.getByRole("button", { name: /^Copy: the title/ }));
    expect(copied).toHaveBeenLastCalledWith("The Boat That Would Not Sink");
  });

  it("asks again with a wish, and says why it did not work", async () => {
    const user = clock();
    const server = open(film(ADVICE));
    await user.type(await screen.findByLabelText(/What should be different/), " funnier ");
    await user.click(screen.getByRole("button", { name: /^Suggest new ones/ }));
    server.set(
      `GET ${PATH}`,
      film(ADVICE, { step_problem: { kind: "publishing", how: "failed", error: "try it again", at: "x" } }),
    );
    await vi.advanceTimersByTimeAsync(3_100);
    expect(await screen.findByRole("alert")).toHaveTextContent("try it again");
    expect(server.sent(`POST ${PATH}/publishing`)).toEqual([{ wish: "funnier" }]);
    expect(screen.getByLabelText(/What should be different/)).toHaveValue(" funnier ");
  });

  it("goes on waiting for suggestions that were asked for before", async () => {
    clock();
    const server = open(film(undefined, { running_job: { kind: "publishing" } }));
    expect(await screen.findByRole("button", { name: /^Looking at the film/ })).toBeDisabled();
    server.set(`GET ${PATH}`, film({ ...ADVICE, sources: [] }));
    await vi.advanceTimersByTimeAsync(3_100);
    await waitFor(() => expect(screen.getByText(/No web search was used/)).toBeVisible());
  });

  it("shows what Legal found, or that nobody looked", async () => {
    open(film({ ...ADVICE, legal: { read: true, found: [{ name: "Example Brand", reason: "a brand" }] } }));
    expect(await screen.findByText("Example Brand: a brand")).toBeVisible();
    open(film({ ...ADVICE, legal: { read: false, found: [] } }));
    expect(await screen.findByText("Not checked by Legal")).toBeVisible();
  });
});

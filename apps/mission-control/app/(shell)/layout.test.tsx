/** The frame around every page: navigation, palette, shortcuts, tour, alerts and footer. */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import RootError from "../error";
import RootNotFound from "../not-found";
import { AT, agent, crew, health, production } from "../lib/test/fixtures";
import { refuse, serve, unreachable } from "../lib/test/gateway";
import { address, push } from "../lib/test/navigation";
import UnlockPage from "../unlock/page";
import DashboardRedirect from "./dashboard/page";
import ShellError from "./error";
import ShellLayout from "./layout";
import ShellLoading from "./loading";
import ShellNotFound from "./not-found";

const alert = (id: string, over: object = {}) => ({
  alert_id: id,
  severity: "critical",
  state: "open",
  title: `Alert ${id}`,
  source: "render-worker",
  created_at: AT,
  recommendation: "Restart it",
  ...over,
});

function shell(routes: Parameters<typeof serve>[0] = {}) {
  const server = serve({
    "GET /health": health(),
    "GET /v1/operations/alerts": [],
    "GET /v1/productions": { productions: [production({ title: "Paper Boat" })] },
    "GET /v1/operations/agents": crew([agent("STUDIO-02", "Director", { pod: "camera" })]),
    ...routes,
  });
  render(
    <ShellLayout>
      <input type="search" aria-label="Search this page" />
    </ShellLayout>,
  );
  return server;
}

const palette = () => screen.findByRole("dialog", { name: "Command palette" });
const tour = (step: number) => screen.findByRole("dialog", { name: `Guided tour step ${step} of 5` });

beforeEach(() => window.localStorage.setItem("hgr-tour-seen-v1", "1"));

describe("navigation and footer", () => {
  it("marks the page the person is on", () => {
    address.pathname = "/productions/detail";
    shell();
    const nav = screen.getByRole("navigation", { name: "Primary" });
    expect(within(nav).getByRole("link", { name: "Productions" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "Home" })).not.toHaveAttribute("aria-current");
  });

  it("says whether the runtime answers", async () => {
    shell();
    expect(screen.getByText("Checking runtime…")).toBeVisible();
    expect(await screen.findByText("Runtime connected")).toBeVisible();
  });

  it("says when the runtime is offline", async () => {
    shell({ "GET /health": unreachable });
    expect(await screen.findByText("Runtime offline")).toBeVisible();
  });
});

describe("command palette", () => {
  it("lists every page and opens one with the keyboard", async () => {
    shell();
    await userEvent.keyboard("{Control>}k{/Control}");
    const search = within(await palette()).getByRole("combobox");
    await waitFor(() => expect(search).toHaveFocus());
    await userEvent.keyboard("{ArrowDown}{ArrowDown}{ArrowUp}{Enter}");
    expect(push).toHaveBeenCalledWith("/productions");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("finds pages, productions and crew by name", async () => {
    shell();
    await userEvent.click(screen.getByRole("button", { name: /Search…/ }));
    const box = await palette();
    const search = within(box).getByRole("combobox");
    await userEvent.type(search, "boat");
    await userEvent.click(await within(box).findByRole("option", { name: /Paper Boat/ }));
    expect(push).toHaveBeenLastCalledWith("/productions/detail?id=prod-1");

    await userEvent.click(screen.getByRole("button", { name: /Search…/ }));
    const again = await palette();
    await userEvent.type(within(again).getByRole("combobox"), "director");
    expect(await within(again).findByRole("option", { name: /Director/ })).toBeVisible();
    await userEvent.click(within(again).getByRole("button", { name: "Clear search" }));
    expect(within(again).getByRole("option", { name: /Keyboard shortcuts/ })).toBeVisible();
  });

  it("says when nothing matches, and closes on Escape or a click beside it", async () => {
    shell({ "GET /v1/productions": unreachable, "GET /v1/operations/agents": unreachable });
    const open = screen.getByRole("button", { name: /Search…/ });
    await userEvent.click(open);
    await userEvent.type(within(await palette()).getByRole("combobox"), "zzz");
    expect(await screen.findByText("No results for “zzz”")).toHaveAttribute("role", "status");
    expect(within(await palette()).getByRole("combobox")).toHaveAttribute("aria-expanded", "false");
    // The keyboard stays in the box while it is open, and goes back to where it was.
    await userEvent.tab();
    expect(screen.getByRole("button", { name: "Clear search" })).toHaveFocus();
    await userEvent.tab();
    expect(within(await palette()).getByRole("combobox")).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(open).toHaveFocus();
    await userEvent.click(open);
    await userEvent.click(await palette());
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("opens the shortcut sheet", async () => {
    shell();
    await userEvent.click(screen.getByRole("button", { name: /Search…/ }));
    await userEvent.click(within(await palette()).getByRole("option", { name: /Keyboard shortcuts/ }));
    const sheet = await screen.findByRole("dialog", { name: "Keyboard shortcuts" });
    const close = within(sheet).getByRole("button", { name: "Close" });
    expect(close).toHaveFocus();
    await userEvent.tab();
    expect(close).toHaveFocus();
    await userEvent.tab({ shift: true });
    expect(close).toHaveFocus();
    await userEvent.click(close);
    expect(sheet).not.toBeInTheDocument();
  });
});

describe("keyboard shortcuts", () => {
  it.each([
    ["n", "/productions"],
    ["d", "/"],
    ["m", "/screening"],
    ["a", "/agents"],
    ["b", "/protocol-bus"],
    [",", "/settings"],
  ])("Ctrl+%s opens %s", async (key, href) => {
    shell();
    await userEvent.keyboard(`{Control>}${key}{/Control}`);
    expect(push).toHaveBeenCalledExactlyOnceWith(href);
  });

  it("leaves the keys alone while the person types", async () => {
    shell();
    await userEvent.click(screen.getByLabelText("Search this page"));
    await userEvent.keyboard("{Control>}n{/Control}");
    expect(push).not.toHaveBeenCalled();
  });

  it("Ctrl+F goes to the page's own search, Ctrl+? shows and Escape hides the sheet", async () => {
    shell();
    await userEvent.keyboard("{Control>}?{/Control}");
    expect(screen.getByRole("dialog", { name: "Keyboard shortcuts" })).toBeVisible();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await userEvent.keyboard("{Control>}f{/Control}");
    expect(screen.getByLabelText("Search this page")).toHaveFocus();
  });

  it("Space pauses the protocol bus, only on its own page", async () => {
    const toggled = vi.fn();
    window.addEventListener("protocol-bus-toggle-live", toggled);
    address.pathname = "/protocol-bus";
    shell();
    await userEvent.keyboard(" ");
    expect(toggled).toHaveBeenCalledOnce();
    // On a button, Space presses that button and nothing else.
    screen.getAllByRole("button")[0].focus();
    await userEvent.keyboard(" ");
    expect(toggled).toHaveBeenCalledOnce();
    window.removeEventListener("protocol-bus-toggle-live", toggled);
  });
});

describe("guided tour", () => {
  const reopen = () => userEvent.keyboard("{Control>}g{/Control}");

  it("shows by itself on the first visit, once", async () => {
    window.localStorage.clear();
    shell();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(await tour(1)).toHaveTextContent("Welcome to theStudio");
    await userEvent.click(screen.getByRole("button", { name: "Skip tour" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(window.localStorage.getItem("hgr-tour-seen-v1")).toBe("1");
    // Reopening used to work only after a reload.
    await reopen();
    expect(await tour(1)).toBeVisible();
  });

  it("walks through every step and back", async () => {
    shell();
    await reopen();
    for (const step of [2, 3, 4, 5]) {
      await userEvent.click(screen.getByRole("button", { name: "Next →" }));
      expect(await tour(step)).toBeVisible();
    }
    await userEvent.click(screen.getByRole("button", { name: "← Back" }));
    expect(await tour(4)).toHaveTextContent("Start a new production");
    await userEvent.keyboard("{ArrowRight}");
    await userEvent.click(await screen.findByRole("button", { name: "Finish ✓" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("works from the keyboard: one step per Enter, and the focus comes back", async () => {
    shell();
    const search = screen.getByRole("button", { name: /Search…/ });
    search.focus();
    await reopen();
    expect(await tour(1)).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(await tour(2)).toHaveFocus();
    // Enter on a button used to press it and move on as well.
    screen.getByRole("button", { name: "Next →" }).focus();
    await userEvent.keyboard("{Enter}");
    expect(await tour(3)).toBeVisible();
    screen.getByRole("button", { name: "← Back" }).focus();
    await userEvent.keyboard("{Enter}");
    expect(await tour(2)).toBeVisible();
    await userEvent.keyboard("{ArrowLeft}");
    expect(await tour(1)).toBeVisible();
    fireEvent(window, new Event("resize"));
    await userEvent.keyboard("{Escape}");
    expect(search).toHaveFocus();
  });
});

describe("the alert bell", () => {
  it("counts open alerts and shows them", async () => {
    shell({ "GET /v1/operations/alerts": [alert("a"), alert("b", { state: "resolved", recommendation: "" })] });
    await userEvent.click(await screen.findByRole("button", { name: "Alerts — 1 open" }));
    const drawer = screen.getByRole("dialog", { name: "Alert notifications" });
    expect(within(drawer).getAllByRole("listitem")).toHaveLength(2);
    expect(drawer).toHaveTextContent("Restart it");
    expect(drawer).toHaveTextContent("The film renderer");
    await userEvent.keyboard("{Escape}");
    expect(drawer).not.toBeInTheDocument();
    const bell = screen.getByRole("button", { name: "Alerts — 1 open" });
    expect(bell).toHaveFocus();
    await userEvent.click(bell);
    await userEvent.click(screen.getByRole("main"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("says when there are none", async () => {
    shell();
    await userEvent.click(await screen.findByRole("button", { name: "Alerts — 0 open" }));
    expect(screen.getByText("No alerts — system is healthy.")).toBeVisible();
  });

  it("tells the person about critical alerts while they are in another window", async () => {
    const shown = vi.fn();
    class FakeNotification {
      static permission = "granted";
      constructor(title: string, options: { body: string }) {
        shown(title, options.body);
      }
    }
    vi.stubGlobal("Notification", FakeNotification);
    vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    shell({ "GET /v1/operations/alerts": [alert("a"), alert("b", { severity: "low" })] });
    await waitFor(() => expect(shown).toHaveBeenCalled());
    expect(shown.mock.calls).toEqual([["theStudio: critical alert", "Alert a"]]);
    vi.restoreAllMocks();
  });
});

describe("the desktop title bar", () => {
  function desktop(platform: string) {
    let tell: (maximized: boolean) => void = () => undefined;
    const api = {
      isMaximized: async () => false,
      getPlatform: async () => platform,
      getAppVersion: async () => "9.9.9",
      onWindowStateChange: (listener: (maximized: boolean) => void) => {
        tell = listener;
        return () => undefined;
      },
      minimizeWindow: vi.fn(),
      maximizeWindow: vi.fn(),
      closeWindow: vi.fn(),
    };
    window.electronAPI = api as unknown as typeof window.electronAPI;
    shell();
    return { api, tell: (maximized: boolean) => tell(maximized) };
  }

  it("has working window buttons, and the app's version is in the footer", async () => {
    const { api, tell } = desktop("win32");
    await userEvent.click(screen.getByRole("button", { name: "Minimize window" }));
    await userEvent.click(screen.getByRole("button", { name: "Maximize window" }));
    await userEvent.click(screen.getByRole("button", { name: "Close window" }));
    for (const press of [api.minimizeWindow, api.maximizeWindow, api.closeWindow]) {
      expect(press).toHaveBeenCalledOnce();
    }
    expect(await screen.findByText("theStudio Console v9.9.9")).toBeVisible();
    act(() => tell(true));
    expect(screen.getByRole("button", { name: "Restore window" })).toBeVisible();
  });

  it("leaves the buttons to macOS", async () => {
    desktop("darwin");
    await waitFor(() => expect(screen.queryByRole("button", { name: "Close window" })).not.toBeInTheDocument());
  });

  it("is not there in a browser", () => {
    shell();
    expect(screen.queryByRole("button", { name: "Close window" })).not.toBeInTheDocument();
  });
});

describe("pages for when something is wrong", () => {
  it.each([
    ["a page", ShellError],
    ["the app", RootError],
  ])("hides paths and addresses when %s crashes, and tries again", async (_what, ErrorPage) => {
    const reset = vi.fn();
    const error = new Error("Cannot open C:\\Users\\me\\x.db from http://localhost:8200/v1");
    render(<ErrorPage error={error} reset={reset} />);
    expect(screen.getByText("Cannot open [path] from [url]")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(reset).toHaveBeenCalledOnce();
  });

  it("leads home from an address that is not there", () => {
    serve({ "GET /health": () => refuse(500, null) });
    render(<ShellNotFound />);
    expect(screen.getByRole("link", { name: "Go home" })).toHaveAttribute("href", "/");
    render(<RootNotFound />);
    expect(screen.getByRole("link", { name: "View productions" })).toHaveAttribute("href", "/productions");
  });

  it("shows that a page loads", () => {
    render(<ShellLoading />);
    expect(screen.getByRole("heading", { name: "Loading..." })).toBeVisible();
  });

  it("sends old addresses on", () => {
    expect(() => UnlockPage()).toThrow("redirect to /settings");
    expect(() => DashboardRedirect()).toThrow("redirect to /");
  });
});

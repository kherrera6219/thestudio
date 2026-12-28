/**
 * Every page, dialog, error screen and empty state against axe, in light and dark, and the
 * layout at 320 px and 200% zoom. The two windows of the desktop app are pages of their own.
 */
import path from "node:path";

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import { baseProduction, PID } from "./film-studio";
import { answerStudio, idleStudio, withoutTour } from "./studio-mocks";
import { attachOperatorSession } from "./test-helpers";

const PAGES = ["/", "/productions", "/screening", "/agents", "/protocol-bus", "/health", "/alerts", "/databases", "/audit", "/settings"];
const THEMES = ["light", "dark"] as const;

/** What axe finds on the page as it stands, one line for each rule. */
async function problems(page: Page, where: string): Promise<string[]> {
  // What fades in is measured once it is there. An animation that is called off is over too.
  await page.evaluate(() => Promise.allSettled(document.getAnimations().map((one) => (one.effect?.getComputedTiming().iterations === Infinity ? null : one.finished))));
  const { violations } = await new AxeBuilder({ page }).exclude("nextjs-portal").analyze();
  return violations.map((v) => `${where} ${v.id}: ${v.nodes.map((node) => node.target.join(" ")).join(", ")}`);
}

/** Dark is the default; light is a choice kept in the browser. */
const inTheme = (page: Page, theme: (typeof THEMES)[number]) =>
  page.addInitScript((chosen) => localStorage.setItem("studio-theme", chosen), theme);

const alert = {
  alert_id: "alert-1",
  severity: "critical",
  state: "open",
  title: "The film renderer does not answer",
  source: "render-worker",
  created_at: "2026-12-26T10:00:00Z",
  recommendation: "Restart Docker Desktop.",
};

test.beforeEach(async ({ page }) => {
  await attachOperatorSession(page);
  await page.emulateMedia({ reducedMotion: "reduce" });
});

for (const theme of THEMES) {
  test.describe(`in ${theme} mode`, () => {
    test.beforeEach(({ page }) => inTheme(page, theme));

    test("every page passes", async ({ page }) => {
      test.setTimeout(120_000);
      await withoutTour(page);
      await answerStudio(page, idleStudio());
      const found: string[] = [];
      for (const address of [...PAGES, "/unlock", "/no-such-page", "/productions/detail"]) {
        await page.goto(address);
        await expect(page.getByRole("heading", { level: 1 }).or(page.getByText("No production selected")).first()).toBeVisible();
        found.push(...(await problems(page, address)));
      }
      expect(found).toEqual([]);
    });

    test("every page passes while the studio answers nothing, and when it has nothing to show", async ({ page }) => {
      test.setTimeout(120_000);
      await withoutTour(page);
      let empty = false;
      await page.route("**/api/gateway/**", (route) => {
        if (!empty) return route.fulfill({ status: 503, json: { detail: "The studio is starting." } });
        // Lists that come without a page around them.
        const bare = /\/(alerts|databases)$/.test(new URL(route.request().url()).pathname);
        return route.fulfill({ json: bare ? [] : { productions: [], agents: [], events: [], entries: [], items: [], total: 0 } });
      });
      const found: string[] = [];
      for (const state of ["error", "empty"]) {
        empty = state === "empty";
        for (const address of [...PAGES, `/productions/detail?id=${PID}`]) {
          await page.goto(address);
          await page.waitForLoadState("networkidle");
          found.push(...(await problems(page, `${state} ${address}`)));
        }
      }
      expect(found).toEqual([]);
    });

    test("the screen for a page that broke passes", async ({ page }) => {
      await withoutTour(page);
      // An answer that no page can show.
      await answerStudio(page, { ...idleStudio(), "GET /v1/operations/alerts": { nonsense: true } });
      await page.goto("/");
      await expect(page.getByRole("heading", { name: /went wrong|hit a problem/ })).toBeVisible();
      expect(await problems(page, "broken")).toEqual([]);
    });

    test("every dialog passes", async ({ page }) => {
      test.setTimeout(60_000);
      await answerStudio(page, {
        ...idleStudio(),
        "GET /v1/operations/alerts": [alert],
        [`GET /v1/productions/${PID}`]: baseProduction("draft"),
        [`GET /v1/productions/${PID}/assets`]: { assets: [] },
      });
      const found: string[] = [];
      const dialog = (name: string | RegExp) => page.getByRole("dialog", { name });
      await page.goto(`/productions/detail?id=${PID}`);

      await expect(dialog(/^Guided tour/)).toBeVisible();
      found.push(...(await problems(page, "tour")));
      await page.keyboard.press("Escape");

      await page.keyboard.press("Control+k");
      await expect(dialog("Command palette")).toBeVisible();
      found.push(...(await problems(page, "palette")));
      await page.keyboard.type("nothing like this");
      await expect(page.getByText(/^No results for/)).toBeVisible();
      found.push(...(await problems(page, "empty palette")));
      await page.keyboard.press("Escape");

      await page.keyboard.press("Control+Shift+?");
      await expect(dialog("Keyboard shortcuts")).toBeVisible();
      found.push(...(await problems(page, "shortcuts")));
      await page.keyboard.press("Escape");

      await page.getByRole("button", { name: /^Alerts/ }).click();
      await expect(dialog("Alert notifications")).toContainText("The film renderer");
      found.push(...(await problems(page, "alerts")));
      await page.keyboard.press("Escape");

      await page.getByRole("button", { name: /trash/i }).click();
      await expect(dialog(/trash/i)).toBeVisible();
      found.push(...(await problems(page, "question")));
      expect(found).toEqual([]);
    });
  });
}

for (const [name, size] of [
  ["320 px wide", { width: 320, height: 640 }],
  // A 1280 px window at 200% shows half as many of the page's own pixels.
  ["at 200% zoom", { width: 640, height: 360 }],
] as const) {
  test(`nothing is cut off ${name}`, async ({ page }) => {
    test.setTimeout(90_000);
    await withoutTour(page);
    await page.setViewportSize(size);
    await answerStudio(page, { ...idleStudio(), [`GET /v1/productions/${PID}`]: baseProduction("draft") });
    const wide: string[] = [];
    for (const address of [...PAGES, `/productions/detail?id=${PID}`]) {
      await page.goto(address);
      await page.waitForLoadState("networkidle");
      // Only a box made to scroll sideways, such as a table's, may be wider than the window.
      wide.push(
        ...(await page.evaluate((at) => {
          const scrolls = (element: Element | null): boolean =>
            element !== null &&
            element !== document.documentElement &&
            (["auto", "scroll"].includes(getComputedStyle(element).overflowX) || scrolls(element.parentElement));
          return [...document.querySelectorAll("body *")]
            .filter((one) => {
              const { right, left, width, height } = one.getBoundingClientRect();
              return width > 1 && height > 1 && (right > window.innerWidth + 1 || left < -1) && !scrolls(one.parentElement) && !one.closest(".sr-only, .skip-link, nextjs-portal");
            })
            .slice(0, 5)
            .map((one) => `${at} ${one.tagName} .${one.getAttribute("class")} ${Math.round(one.getBoundingClientRect().right)}`);
        }, address)),
      );
    }
    expect(wide).toEqual([]);
  });
}

test("dialogs fit a 320 px window", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await answerStudio(page, { ...idleStudio(), "GET /v1/operations/alerts": [alert] });
  await page.goto("/");
  const inside = async (what: string) => {
    const box = (await page.getByRole("dialog").locator("xpath=descendant-or-self::*[self::div][not(contains(@class,'backdrop'))][1]").boundingBox())!;
    expect(box.x, what).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width, what).toBeLessThanOrEqual(320);
  };
  await expect(page.getByRole("dialog", { name: /^Guided tour/ })).toBeVisible();
  await inside("tour");
  await page.keyboard.press("Escape");
  await page.keyboard.press("Control+k");
  await inside("palette");
  await page.keyboard.press("Escape");
  await page.keyboard.press("Control+Shift+?");
  await inside("shortcuts");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: /^Alerts/ }).click();
  await inside("alerts");
});

test("nothing keeps moving for a person who asked for less motion", async ({ page }) => {
  await withoutTour(page);
  await answerStudio(page, { ...idleStudio(), "GET /v1/productions": () => new Promise(() => undefined) });
  const moving = async () => {
    let count = 0;
    for (const address of ["/", "/productions", "/protocol-bus"]) {
      await page.goto(address);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      count += await page.evaluate(
        () => document.getAnimations().filter((one) => one.effect?.getComputedTiming().iterations === Infinity).length,
      );
    }
    return count;
  };
  expect(await moving()).toBe(0);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  expect(await moving(), "there is something that this switches off").toBeGreaterThan(0);
});

test.describe("the windows of the desktop app", () => {
  const file = (name: string) => `file://${path.resolve(__dirname, "../electron", name)}`;

  test("the first window passes, and names the field that has the focus", async ({ page }) => {
    await page.goto(file("setup-wizard.html"));
    expect(await problems(page, "setup")).toEqual([]);
    await page.getByText("What stays on this PC").click();
    await page.getByLabel("Gemini API key").fill("not a key");
    expect(await problems(page, "setup, filled in")).toEqual([]);
    await page.setViewportSize({ width: 320, height: 640 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  });

  test("the starting window passes while it works and when it failed", async ({ page }) => {
    await page.addInitScript(() => {
      const wide = window as unknown as Record<string, unknown>;
      wide.startingAPI = { onStatus: (tell: unknown) => (wide.tell = tell), openLogs: () => undefined, hide: () => undefined };
    });
    await page.goto(file("starting.html"));
    const tell = (update: object) => page.evaluate((said) => (window as unknown as { tell: (update: object) => void }).tell(said), update);
    const steps = [{ id: "a", label: "Check Docker" }, { id: "b", label: "Download" }];
    await tell({ steps, step: "b", detail: "Downloading", progress: 40, throughput: "3 MB/s", log: "pulling" });
    expect(await problems(page, "starting")).toEqual([]);
    await tell({ step: "b", failed: true, title: "theStudio could not start", detail: "The download stopped." });
    expect(await problems(page, "failed")).toEqual([]);
  });
});

test("the skip link is the first stop", async ({ page }) => {
  await withoutTour(page);
  await answerStudio(page, idleStudio());
  await page.goto("/");
  await page.keyboard.press("Tab");
  await expect(page.locator(".skip-link")).toBeFocused();
});

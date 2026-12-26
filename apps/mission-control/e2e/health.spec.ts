import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import { attachOperatorSession, studioHealth } from "./test-helpers";

type Pc = { docker: string; stopped: string[] };

/** The desktop app around the page; `setPc` changes what Docker says from then on. */
async function inDesktopApp(page: Page, start: Pc) {
  let pc = start;
  await page.exposeFunction("askDocker", () => ({
    docker: pc.docker,
    services: [["postgres", "The database"], ["orchestrator", "The studio service"], ["api-gateway", "The gateway"], ["render-worker", "The film renderer"]].map(
      ([service, label]) => ({ service, label, state: pc.stopped.includes(service) ? "stopped" : "running", detail: null }),
    ),
    drive: { freeBytes: 212e9, totalBytes: 512e9 },
  }));
  await page.addInitScript(() => {
    const known: Record<string, unknown> = {
      pcHealth: () => (window as unknown as { askDocker: () => Promise<unknown> }).askDocker(),
      isMaximized: async () => false,
      getPlatform: async () => "win32",
      getAppVersion: async () => "2.4.0",
      onWindowStateChange: () => () => undefined,
      secondCopy: async () => null,
      updateTray: () => undefined,
    };
    (window as unknown as { electronAPI: unknown }).electronAPI = known;
  });
  return { setPc: (next: Pc) => void (pc = next) };
}

/** The studio answers until it is taken down; then nothing on this page's own server helps. */
async function studio(page: Page) {
  const about = { up: true };
  await page.route("**/api/gateway/**", (route) => {
    if (!about.up) return route.abort("connectionrefused");
    const { pathname } = new URL(route.request().url());
    const well = studioHealth();
    well.items = well.items.filter((one) => one.state === "ok");
    if (pathname.endsWith("/v1/operations/health")) return route.fulfill({ json: well });
    return route.fulfill({ status: 404, json: { detail: "Not here." } });
  });
  return about;
}

test.beforeEach(async ({ page }) => {
  // The tour would cover the page.
  await page.addInitScript(() => localStorage.setItem("hgr-tour-seen-v1", "1"));
  await attachOperatorSession(page);
});

for (const colorScheme of ["light", "dark"] as const) {
  test(`the desktop app names what stopped within 30 seconds, with the whole studio down (${colorScheme})`, async ({ page }) => {
    test.setTimeout(60_000);
    if (colorScheme === "light") await page.addInitScript(() => localStorage.setItem("studio-theme", "light"));
    const desktop = await inDesktopApp(page, { docker: "running", stopped: [] });
    const about = await studio(page);
    await page.goto("/health");
    await expect(page.getByText("Everything is all right")).toBeVisible();

    about.up = false;
    desktop.setPc({ docker: "running", stopped: ["postgres"] });
    const list = page.getByRole("list", { name: "Needs attention" });
    await expect(list.getByRole("heading", { name: "The database has stopped" })).toBeVisible({ timeout: 30_000 });
    await expect(list.getByRole("heading")).toHaveCount(1);
    await expect(list).toContainText("Choose Start studio");
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  });
}

test("a browser says plainly what it can't know when the studio is down", async ({ page }) => {
  // The console's own server runs, and its gateway answers 503 to everything.
  await page.goto("/health");
  await expect(page.getByRole("heading", { name: "The studio does not answer" })).toBeVisible();
  await expect(page.getByText(/can't see which part/)).toBeVisible();
  await expect(page.getByText(/Reference: \S+-\S+-\S+/)).toBeVisible();
  await expect(page.getByText("Everything is all right")).toHaveCount(0);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
});

test("the Health page fits a narrow window", async ({ page }) => {
  await page.setViewportSize({ width: 380, height: 900 });
  await page.route("**/api/gateway/v1/operations/health", (route) => route.fulfill({ json: studioHealth() }));
  await page.goto("/health");
  await expect(page.getByRole("heading", { name: "The film renderer does not answer" })).toBeVisible();
  const [wide, seen] = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]);
  expect(wide).toBeLessThanOrEqual(seen);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
});

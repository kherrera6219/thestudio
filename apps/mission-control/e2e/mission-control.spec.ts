import { expect, test } from "@playwright/test";

import { answerStudio, idleStudio } from "./studio-mocks";
import { attachOperatorSession } from "./test-helpers";

test.beforeEach(async ({ page }) => {
  await attachOperatorSession(page);
});

test("operations views render runtime and agent persona detail", async ({ page }) => {
  await answerStudio(page, idleStudio());

  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Home", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Studio services" })).toBeVisible();
  await expect(page.getByText("The gateway", { exact: true })).toBeVisible();

  await page.goto("/agents");
  await expect(page.getByRole("heading", { name: "Crew", exact: true })).toBeVisible();
  await expect(page.getByText("Roles on the crew")).toBeVisible();
  // All rows render (no windowing); busy means a step is really running.
  await expect(page.getByText(/busy only while one of its steps is running/i)).toBeVisible();
  await page.getByRole("button", { name: /Screenwriter/ }).first().click();
  await expect(page.getByRole("heading", { name: "About the Screenwriter" })).toBeVisible();
  await expect(page.getByRole("main")).not.toContainText(/STUDIO-\d/);
  await expect(page.getByRole("heading", { name: "Persona", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "What good work looks like" })).toBeVisible();
  await expect(page.getByText("Guessing at a cause")).toBeVisible();
  await expect(page.getByRole("heading", { name: "By kind of production" })).toBeVisible();
  await expect(page.getByText("Follow the music")).toBeVisible();
});

test("settings and vault flows are regression covered", async ({ page }) => {
  await answerStudio(page, idleStudio());

  await page.goto("/settings");
  await expect(page.getByRole("heading", { name: "Settings", exact: true })).toBeVisible();

  const slotRow = page.getByRole("row", { name: /^Screenwriter key/ });
  await slotRow.getByRole("button", { name: "Configure" }).click();

  await page.getByLabel("New key").fill("sk-ant-e2e-secret-123456");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Saved the Screenwriter key.")).toBeVisible();

  await page.getByRole("button", { name: "Test" }).click();
  await expect(page.getByText(/Valid:/)).toBeVisible();

  await page.getByRole("button", { name: "Clear" }).click();
  await expect(page.getByText("Cleared the Screenwriter key.")).toBeVisible();

  await expect(page.getByRole("heading", { name: "Settings file" })).toBeVisible();
});

test("a backup can be made and restored from Settings", async ({ page }) => {
  await answerStudio(page, idleStudio());
  const backup = {
    name: "studio-backup-20261225-090000",
    created_at: "2026-12-25T09:00:00.000Z",
    kind: "manual",
    with_media: true,
    productions: 3,
    media_files: 41,
    bytes: 1_430_000_000,
    added_bytes: 1_430_000_000,
  };
  let backups: (typeof backup)[] = [];
  let job: { kind: string; status: string; error: string | null } | null = null;
  let restored: unknown = null;
  await page.route("**/api/gateway/v1/maintenance/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/upkeep")) {
      await route.fulfill({ json: { on: true, waiting: false, tasks: [], media_cleanup: { enabled: false, days: 30 } } });
      return;
    }
    if (path.endsWith("/backups") && route.request().method() === "GET") {
      await route.fulfill({ json: { folder: "C:\\studio\\backups", backups, job } });
      if (job?.status === "running") {
        job = { ...job, status: job.kind === "backup" ? "finished" : "failed", error: "The disk is full." };
        backups = [backup];
      }
      return;
    }
    job = { kind: path.endsWith("/restore") ? "restore" : "backup", status: "running", error: null };
    if (job.kind === "restore") restored = route.request().postDataJSON();
    await route.fulfill({ status: 202, json: job });
  });

  await page.goto("/settings");
  await page.getByRole("button", { name: "Back up now" }).click();
  await expect(page.getByRole("button", { name: "Backing up…" })).toBeDisabled();
  await expect(page.getByText("The backup is ready")).toBeVisible();
  await expect(page.getByText("3 productions, 41 media files, made by you")).toBeVisible();
  await expect(page.getByText("1.4 GB")).toBeVisible();

  await page.getByRole("button", { name: /^Restore the backup of/ }).click();
  expect(restored).toBeNull();
  await page.getByRole("button", { name: "Restore", exact: true }).click();
  await expect(page.getByText("The disk is full.")).toBeVisible();
  expect(restored).toEqual({ name: backup.name });
});

test("error states surface actionable UI messaging", async ({ page }) => {
  await answerStudio(page, idleStudio());
  await page.route("**/api/gateway/v1/productions**", (route) =>
    route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: "Productions unavailable for test." }) }),
  );

  await page.goto("/productions");
  await expect(page.getByText("Productions unavailable for test.").first()).toBeVisible();
});

test("the console is dark unless another color mode is chosen in Settings", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await answerStudio(page, idleStudio());
  const scheme = () => page.evaluate(() => getComputedStyle(document.documentElement).colorScheme);

  await page.goto("/settings");
  await expect(page.getByRole("button", { name: "Dark", exact: true })).toHaveAttribute("aria-pressed", "true");
  expect(await scheme()).toBe("dark");

  await page.getByRole("button", { name: "Light", exact: true }).click();
  await page.reload();
  await expect(page.getByRole("button", { name: "Light", exact: true })).toHaveAttribute("aria-pressed", "true");
  expect(await scheme()).toBe("light");

  await page.getByRole("button", { name: "Use Windows setting" }).click();
  expect(await scheme()).toBe("light dark");

  await page.getByRole("button", { name: "Dark", exact: true }).click();
  expect(await scheme()).toBe("dark");
});

test("the menu can be used in a narrow window", async ({ page }) => {
  await page.setViewportSize({ width: 480, height: 900 });
  await answerStudio(page, idleStudio());

  await page.goto("/");
  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Productions" }).click();
  await expect(page).toHaveURL(/\/productions$/);
});

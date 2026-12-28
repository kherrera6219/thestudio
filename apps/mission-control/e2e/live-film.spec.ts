/**
 * A person makes a film in the console, against the real studio: nothing is mocked.
 * The stack runs in sample mode, so the film is made of test patterns and costs nothing.
 */
import { expect, test } from "@playwright/test";

const FILM_TIMEOUT_MS = 12 * 60_000;

test("an idea typed in the console becomes a film that plays and is delivered", async ({ page: first, context }) => {
  let page = first;
  const title = `Console film ${Date.now()}`;

  await page.goto("/");
  // The tour opens on a first visit and covers part of the page.
  await page.getByRole("button", { name: "Skip tour" }).click();
  await page
    .getByRole("textbox", { name: "What do you want to make?" })
    .fill(`${title}. A small robot finds a lost kite and brings it home. 15 seconds.`);
  await page.getByRole("button", { name: "Start with the Producer" }).click();

  await expect(page.getByRole("heading", { name: title, level: 1 })).toBeVisible();
  // Before anything else: on a stack with real providers this must stop here.
  await expect(page.getByText("Sample film", { exact: true })).toBeVisible();
  await expect(page.getByText("7 of 7 filled in")).toBeVisible();

  await page.getByRole("button", { name: "Run rights check" }).click();
  await expect(page.getByText("Clear", { exact: true })).toBeVisible();
  await page.getByLabel("Spend cap (USD)").fill("0");
  await page.getByRole("button", { name: "Lock brief and cap" }).click();
  await page.getByRole("button", { name: "Write script and storyboard" }).click();
  // The writers go on when nobody looks.
  const address = page.url();
  await page.close();
  page = await context.newPage();
  await page.goto(address);
  await page.getByRole("button", { name: "Start filming" }).click();

  const screeningLink = page.getByRole("link", { name: "Open the screening room" });
  await expect(screeningLink).toBeVisible({ timeout: FILM_TIMEOUT_MS });
  await screeningLink.click();

  await page.getByRole("button", { name: title }).click();
  const video = page.locator(".screening-player video");
  await expect(video).toBeVisible();
  const played = await video.evaluate(async (element: HTMLVideoElement) => {
    element.muted = true;
    await element.play();
    await new Promise<void>((resolve, reject) => {
      const late = setTimeout(() => reject(new Error("the film did not play")), 30_000);
      element.addEventListener("timeupdate", () => {
        if (element.currentTime > 1) {
          clearTimeout(late);
          resolve();
        }
      });
    });
    element.pause();
    return { seconds: element.duration, width: element.videoWidth, height: element.videoHeight };
  });
  expect(played.seconds).toBeGreaterThan(14.5);
  expect(played.seconds).toBeLessThan(15.5);
  expect([played.width, played.height]).toEqual([1080, 1920]);
  await expect(page.getByText("Technical check passed.")).toBeVisible();

  await page.getByRole("button", { name: "Approve", exact: true }).click();
  const card = page.getByRole("list", { name: "Productions" }).getByRole("listitem").filter({ hasText: title });
  await expect(card.getByText("Delivered")).toBeVisible();

  await page.goto("/productions");
  await page.getByRole("link", { name: title }).click();
  await expect(page.getByText("This one is delivered.")).toBeVisible();
});

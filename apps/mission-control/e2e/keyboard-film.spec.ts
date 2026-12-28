/**
 * The whole way from an idea to the finished film without a mouse: only Tab, Enter, Space,
 * the arrow keys and typing. Whatever has the focus must show it.
 */
import { expect, test, type Locator, type Page } from "@playwright/test";

import { filmStudio } from "./film-studio";
import { withoutTour } from "./studio-mocks";
import { attachOperatorSession } from "./test-helpers";

/** Walks with the Tab key until `wanted` has the focus. */
async function tabTo(page: Page, wanted: Locator): Promise<void> {
  await expect(wanted).toBeVisible();
  await expect(wanted).toBeEnabled();
  for (let presses = 0; presses < 120; presses += 1) {
    if (await wanted.evaluate((element) => element === document.activeElement)) return;
    await page.keyboard.press("Tab");
    const unseen = await page.evaluate(() => {
      const focused = document.activeElement as HTMLElement | null;
      if (!focused || focused === document.body || focused.tagName === "NEXTJS-PORTAL") return null;
      const style = getComputedStyle(focused);
      const ring = (style.outlineStyle !== "none" && style.outlineWidth !== "0px") || style.boxShadow !== "none";
      return ring ? null : focused.outerHTML.slice(0, 200);
    });
    expect(unseen, "has the focus and does not show it").toBeNull();
  }
  throw new Error("The Tab key never got there");
}

async function press(page: Page, wanted: Locator, key = "Enter"): Promise<void> {
  await tabTo(page, wanted);
  await page.keyboard.press(key);
}

async function write(page: Page, wanted: Locator, text: string): Promise<void> {
  await tabTo(page, wanted);
  await page.keyboard.press("Control+a");
  await page.keyboard.type(text);
}

test("a film can be made from idea to delivery with the keyboard alone", async ({ page }) => {
  test.setTimeout(90_000);
  await attachOperatorSession(page);
  await withoutTour(page);
  const studio = await filmStudio(page);
  const button = (name: string) => page.getByRole("button", { name, exact: true });

  await page.goto("/");
  await press(page, page.getByRole("link", { name: "Skip to main content" }));
  await expect(page.locator("#main-content")).toBeFocused();
  await press(page, page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Productions" }));
  await expect(page).toHaveURL(/\/productions$/);

  await write(page, page.getByRole("textbox", { name: "What do you want to make?" }), "A paper boat in the rain.");
  await press(page, button("Start with the Producer"));
  await expect(page).toHaveURL(/\/productions\/detail/);

  // The Producer's question: the arrow keys choose, Space confirms.
  await tabTo(page, page.getByRole("radio", { name: /Families/ }));
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("radio", { name: /Young adults/ })).toBeChecked();
  await page.keyboard.press("ArrowUp");
  await expect(page.getByRole("radio", { name: /Families/ })).toBeChecked();
  await press(page, button("Send answer"), "Space");
  await expect(page.getByText("Families it is.")).toBeVisible();

  await press(page, button("Run rights check"));
  await expect(page.getByText(/No real people, brands or copyrighted work found/)).toBeVisible();
  await write(page, page.getByLabel("Spend cap (USD)"), "20");
  await press(page, button("Lock brief and cap"));
  await expect(page.getByText("Brief locked", { exact: true })).toBeVisible();

  await press(page, button("Write script and storyboard"));
  await expect(page.getByRole("cell", { name: "The boat on a gutter stream" })).toBeVisible();
  await press(page, button("Start filming"));
  await expect(page.getByText("In production", { exact: true })).toBeVisible();

  // Stop asks first; Escape says no, and the focus is back on Stop.
  await press(page, button("Stop"));
  const question = page.getByRole("dialog", { name: "Stop after the current clips?" });
  await expect(question).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(question).toHaveCount(0);
  await expect(button("Stop")).toBeFocused();

  // A shot plays in place, and closing it leaves the focus on its button.
  await press(page, button("Watch shot s1"));
  await press(page, button("Close shot s1"));
  await expect(button("Watch shot s1")).toBeFocused();

  studio.finishTheCut();
  await expect(page.getByText("Ready to screen", { exact: true }).first()).toBeVisible({ timeout: 20_000 });
  await press(page, page.getByRole("main").getByRole("link", { name: /screening room/i }).first());
  await expect(page).toHaveURL(/\/screening/);
  await write(page, page.getByLabel("Notes for the studio"), "Lovely.");
  await press(page, button("Approve"));
  await expect(page.getByRole("listitem").getByText("Delivered", { exact: true })).toBeVisible();
  expect(studio.posted.at(-1)).toMatchObject({
    path: "/v1/productions/prod-e2e-001/review",
    body: { decision: "approve", master_asset_id: "m1" },
  });
});

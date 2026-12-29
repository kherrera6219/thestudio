import fs from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import os from "node:os";
import path from "node:path";

import { test, expect, type ElectronApplication, type Page } from "@playwright/test";
import { _electron as electron } from "playwright";

import { unzipTexts } from "../electron/test/unzip";

// Built Electron entry point. `electron:build` compiles electron/main.ts to
// dist/electron/electron/main.js (see package.json "main"). Run that build
// before this suite (the CI job below does `npm run electron:build`).
const ELECTRON_MAIN = path.join(__dirname, "..", "dist", "electron", "electron", "main.js");

let app: ElectronApplication;
let page: Page;
let gateway: http.Server;
let savedTo: string;

const VIDEO = Buffer.from("not a real video, but the bytes must arrive unchanged");
const MASTERS = {
  production_id: "p1",
  status: "in_review",
  masters: [
    {
      asset_id: "m1",
      role: "tiktok",
      duration_s: 70,
      width: 1080,
      height: 1920,
      created_at: "2026-12-24T10:00:00Z",
      metadata: { platform: "tiktok", aspect_ratio: "9:16" },
    },
  ],
  reviews: [],
};

/** Just enough of the gateway for the screening room to show one cut. */
function answer(request: http.IncomingMessage, response: http.ServerResponse): void {
  const url = request.url ?? "";
  if (url.startsWith("/v1/productions/p1/assets/m1/content")) {
    response.writeHead(200, { "content-type": "video/mp4" }).end(VIDEO);
    return;
  }
  const production = {
    production_id: "p1",
    title: "Paper Boat",
    status: "in_review",
    updated_at: "2026-12-24T10:00:00Z",
    scenes: [],
    metadata: {},
  };
  const payload =
    url === "/v1/productions/p1/masters"
      ? MASTERS
      : url === "/v1/productions/p1"
        ? production
        : url.startsWith("/v1/productions?")
          ? { productions: [production], total: 1, next_cursor: null, status_counts: { in_review: 1 } }
          : null;
  response
    .writeHead(payload ? 200 : 404, { "content-type": "application/json" })
    .end(JSON.stringify(payload ?? { detail: "not mocked" }));
}

test.beforeAll(async () => {
  savedTo = fs.mkdtempSync(path.join(os.tmpdir(), "studio-e2e-"));
  gateway = http.createServer(answer);
  await new Promise<void>((resolve) => gateway.listen(0, "127.0.0.1", resolve));
  app = await electron.launch({
    args: [ELECTRON_MAIN],
    env: {
      ...process.env,
      ELECTRON_E2E: "1",
      MISSION_API_BASE_URL: `http://127.0.0.1:${(gateway.address() as AddressInfo).port}`,
    },
  });
  page = await app.firstWindow();
});

test.afterAll(async () => {
  await app?.close();
  gateway?.close();
  fs.rmSync(savedTo, { recursive: true, force: true });
});

test("app launches and shows the operator window", async () => {
  await expect(page).toHaveTitle(/Studio Console|theStudio/);
});

for (const outside of ["https://example.com", "http://localhost.example.com/", "http://localhost:1/"]) {
  test(`navigation guard keeps ${outside} out of the app`, async () => {
    // The guard refuses every page that isn't the console's own and hands it to the
    // system browser instead, so no second window appears and the first one stays.
    const before = page.url();
    const [newWindow] = await Promise.all([
      app.waitForEvent("window", { timeout: 2_000 }).catch(() => null),
      page.evaluate((url) => {
        window.open(url);
        window.location.href = url;
      }, outside),
    ]);
    expect(newWindow).toBeNull();
    expect(page.url()).toBe(before);
  });
}

test("a cut can be saved and opened in the PC's video app", async () => {
  const target = path.join(savedTo, "my cut.mp4");
  // Stand-ins for the save window and for Windows starting a player.
  await app.evaluate(({ dialog, shell }, filePath) => {
    const seen = globalThis as unknown as { opened: string[]; offered?: string };
    seen.opened = [];
    dialog.showSaveDialog = (async (...args: unknown[]) => {
      seen.offered = (args.at(-1) as { defaultPath?: string }).defaultPath;
      return { canceled: false, filePath };
    }) as typeof dialog.showSaveDialog;
    shell.openPath = async (file: string) => {
      seen.opened.push(file);
      return "";
    };
  }, target);

  await page.goto(new URL("/screening", page.url()).toString());
  await page.getByRole("button", { name: "Save video" }).click();
  await expect(page.getByText(`Saved to ${target}`)).toBeVisible();
  expect(fs.readFileSync(target)).toEqual(VIDEO);

  await page.getByRole("button", { name: "Open in my player" }).click();
  await expect(page.getByText("Opened in your video app.")).toBeVisible();
  const seen = await app.evaluate(() => {
    const { opened, offered } = globalThis as unknown as { opened: string[]; offered: string };
    return { opened, offered };
  });
  expect(path.basename(seen.offered)).toMatch(/^Paper Boat - .*\.mp4$/);
  expect(seen.opened).toHaveLength(1);
  expect(fs.readFileSync(seen.opened[0])).toEqual(VIDEO);
});

test("the support file is made with no services and holds nothing private", async () => {
  // The app's folder and the downloads of this test, not of the person who runs it.
  const downloads = path.join(savedTo, "downloads");
  await app.evaluate(({ app: desktop }, folder) => desktop.setPath("downloads", folder), downloads);
  await page.goto(new URL("/settings", page.url()).toString());
  await page.getByRole("button", { name: "Make a support file" }).click();
  await expect(page.getByText("The support file is saved")).toBeVisible({ timeout: 50_000 });
  await expect(page.getByRole("list", { name: "In the support file" })).toContainText("versions.json");
  const [file] = fs.readdirSync(downloads);
  expect(file).toMatch(/^theStudio support .*\.zip$/);
  const found = await unzipTexts(fs.readFileSync(path.join(downloads, file)));
  expect(JSON.parse(found["versions.json"])).toMatchObject({ system: process.platform, app: expect.stringMatching(/^\d+\./) });
  expect(Object.values(found).join("\n")).not.toContain(os.homedir());
});

test("the choice about Windows notifications is kept", async () => {
  await page.goto(new URL("/settings", page.url()).toString());
  const choice = page.getByRole("checkbox", { name: "Tell me about trouble" });
  await expect(choice).toBeChecked();
  await choice.click();
  await expect(choice).not.toBeChecked();
  await page.reload();
  await expect(choice).not.toBeChecked();
  await choice.click();
  await expect(choice).toBeChecked();
});

test("a page that the desktop app asks for opens in the window", async () => {
  await page.goto(new URL("/settings", page.url()).toString());
  await expect(page.getByRole("heading", { name: "Support file" })).toBeVisible();
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].webContents.send("navigate", "/screening"));
  await expect(page).toHaveURL(/\/screening$/);
});

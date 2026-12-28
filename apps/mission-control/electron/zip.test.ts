// @vitest-environment node
import { expect, it } from "vitest";

import { unzipTexts } from "./test/unzip";
import { zipTexts } from "./zip";

it("writes a zip that another program can read", async () => {
  const entries = [{ name: "READ ME.txt", text: "héllo\r\n" }, { name: "b.json", text: "x".repeat(100_000) }, { name: "empty.txt", text: "" }];
  const zip = zipTexts(entries, new Date(2026, 11, 26, 13, 14, 16));
  expect(zip.length).toBeLessThan(2000);
  expect(await unzipTexts(zip)).toEqual(Object.fromEntries(entries.map(({ name, text }) => [name, text])));
});

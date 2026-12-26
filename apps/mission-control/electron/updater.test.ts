import { createHash, generateKeyPairSync, sign } from "crypto";
import fs from "fs";
import os from "os";
import path from "path";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import updateKeys from "./update-keys.json";
import { CHANNEL, FEED_URL, PRODUCT, SIGNED_AS, compareVersions, installerName, keyId } from "./update-feed";
import { Updater, type UpdaterParts } from "./updater";

function newKey() {
  const { publicKey, privateKey } = generateKeyPairSync("ed25519");
  const raw = Buffer.from(publicKey.export({ format: "jwk" }).x!, "base64url").toString("base64");
  return { raw, privateKey };
}
const owner = newKey();
const stranger = newKey();
const INSTALLER = Buffer.from("the installer ".repeat(1000));

function feed(version: string, change: Record<string, unknown> = {}, key = owner) {
  const payload = Buffer.from(JSON.stringify({
    product: PRODUCT, channel: CHANNEL, version, file: installerName(version), size: INSTALLER.length,
    sha256: createHash("sha256").update(INSTALLER).digest("hex"), published_at: "2026-12-26T00:00:00Z", ...change,
  })).toString("base64");
  const signature = sign(null, Buffer.from(SIGNED_AS + payload), key.privateKey).toString("base64");
  return { format: 1, payload, signatures: [{ key: keyId(key.raw), signature }] };
}

let folder: string;
beforeEach(() => { folder = fs.mkdtempSync(path.join(os.tmpdir(), "updater-")); });
afterEach(() => fs.rmSync(folder, { recursive: true, force: true }));

type Setup = { feed?: unknown; file?: Buffer; answers?: boolean[]; parts?: Partial<UpdaterParts>; offline?: boolean };
function studio(setup: Setup = {}) {
  const requests: { url: string; init: RequestInit }[] = [];
  const answers = [...(setup.answers ?? [])];
  const world = {
    feed: setup.feed, file: setup.file ?? INSTALLER, offline: setup.offline ?? false, time: Date.parse("2026-12-26T08:00:00Z"),
  };
  const parts = {
    version: "2.4.0", release: true, dataDir: folder, keys: [owner.raw],
    fetch: vi.fn(async (url: string, init: RequestInit) => {
      requests.push({ url, init });
      if (world.offline) throw new TypeError("fetch failed");
      const { host, pathname } = new URL(url);
      if (host === "github.com") {
        return new Response(null, { status: 302, headers: { location: `https://objects.githubusercontent.com${pathname}` } });
      }
      if (!pathname.endsWith("update.json")) return new Response(new Uint8Array(world.file));
      if (world.feed === undefined) return new Response("", { status: 404 });
      return new Response(typeof world.feed === "string" ? world.feed : JSON.stringify(world.feed));
    }),
    ask: vi.fn(async () => answers.shift() ?? false),
    notify: vi.fn(), openPage: vi.fn(), isBusy: async () => false,
    runInstaller: vi.fn(async (file: string) => (fs.readFileSync(file).equals(INSTALLER) ? "" : "wrong file")),
    freeBytes: () => 1e12, log: () => undefined, now: () => world.time, ...setup.parts,
  };
  const updater = new Updater(parts);
  const downloaded = async () => {
    await updater.act("download");
    await vi.waitFor(() => expect(updater.status().state).not.toBe("downloading"));
    return updater.status();
  };
  return { updater, parts, requests, world, downloaded, file: path.join(folder, "updates", installerName("2.5.0")) };
}

describe("looking for an update", () => {
  it("tells about a newer version once, and downloads nothing by itself", async () => {
    const { updater, parts, requests, world } = studio({ feed: feed("2.5.0") });
    await updater.tick();
    expect(updater.status()).toMatchObject({ state: "available", newVersion: "2.5.0", canInstall: true, error: null });
    world.time += 25 * 60 * 60_000;
    await updater.tick();
    expect(parts.notify).toHaveBeenCalledTimes(1);
    expect(requests.every(({ url }) => url.endsWith("update.json"))).toBe(true);
    expect(parts.ask).not.toHaveBeenCalled();
  });

  it.each(["2.4.0", "2.3.9"])("offers nothing when the newest release is %s", async (version) => {
    const { updater, parts } = studio({ feed: feed(version) });
    expect(await updater.act("check")).toMatchObject({ state: "current", newVersion: null });
    expect(parts.notify).not.toHaveBeenCalled();
  });

  it("looks once a day, and not at all when it is switched off", async () => {
    const { updater, requests, world, parts } = studio({ feed: feed("2.4.0") });
    await updater.tick();
    const once = requests.length;
    await updater.tick();
    expect(requests).toHaveLength(once);
    await updater.act("off");
    world.time += 48 * 60 * 60_000;
    await updater.tick();
    await new Updater(parts).tick(); // kept over a restart
    expect(requests).toHaveLength(once);
  });

  it("stays off when its settings cannot be read", async () => {
    fs.writeFileSync(path.join(folder, "updates.json"), "{half");
    const { updater, requests } = studio({ feed: feed("2.5.0") });
    await updater.tick();
    expect(requests).toEqual([]);
  });

  it("sends nothing about the person, the PC or the version", async () => {
    const { updater, requests } = studio({ feed: feed("2.5.0") });
    await updater.tick();
    expect(requests[0].url).toBe(FEED_URL);
    for (const { url, init } of requests) {
      expect(new URL(url).search).toBe("");
      expect(init).toMatchObject({ credentials: "omit", redirect: "manual", referrerPolicy: "no-referrer" });
      expect(init.headers).toEqual({ "User-Agent": "theStudio", Accept: "*/*" });
      expect(init.body).toBeUndefined();
    }
  });

  it("is quiet when the PC is offline or there is no release, and says so only when asked", async () => {
    for (const setup of [{ offline: true }, { feed: undefined }]) {
      const { updater, parts, requests } = studio(setup);
      await updater.tick();
      const once = requests.length;
      expect(updater.status()).toMatchObject({ state: "idle", error: null });
      await updater.tick();
      // Without a connection it tries again; an answer is enough for the day.
      expect(requests.length > once).toBe(setup.offline === true);
      expect(parts.notify).not.toHaveBeenCalled();
      expect((await updater.act("check")).error).toMatch(/internet connection/);
    }
  });
});

describe("what is not genuine", () => {
  const good = feed("2.5.0");
  const other = feed("2.6.0");
  it.each([
    ["the notice was changed", { ...good, payload: other.payload }, /not signed/],
    ["someone else signed it", feed("2.5.0", {}, stranger), /not signed/],
    ["someone else signed it under the owner's name",
      { ...feed("2.5.0", {}, stranger), signatures: [{ ...feed("2.5.0", {}, stranger).signatures[0], key: keyId(owner.raw) }] }, /not signed/],
    ["it has no signature", { ...good, signatures: [] }, /not signed/],
    ["it is for another product", feed("2.5.0", { product: "com.example.other" }), /something else/],
    ["it is for another channel", feed("2.5.0", { channel: "candidate" }), /something else/],
    ["it names a release candidate", feed("2.5.0-rc.1"), /no finished version/],
    ["it names a file somewhere else", feed("2.5.0", { file: "../../evil.exe" }), /cannot be read/],
    ["it is no notice", "<html>Sign in to the hotel Wi-Fi</html>", /cannot be read/],
    ["it is empty", "null", /cannot be read/],
    ["it is huge", "x".repeat(100_000), /too large/],
  ])("is refused when %s", async (_case, notice, words) => {
    const { updater, parts } = studio({ feed: notice });
    expect(await updater.act("check")).toMatchObject({ state: "failed", newVersion: null, canInstall: false });
    expect(updater.status().error).toMatch(words);
    await updater.act("download");
    expect(parts.ask).not.toHaveBeenCalled();
    expect(parts.notify).not.toHaveBeenCalled();
  });

  it("refuses an older notice than one it has seen", async () => {
    const { updater, world, parts } = studio({ feed: feed("2.6.0") });
    await updater.act("check");
    world.feed = feed("2.5.0");
    expect(await new Updater(parts).act("check")).toMatchObject({ state: "failed", error: expect.stringMatching(/older/) as string });
  });

  it("follows GitHub nowhere else", async () => {
    const elsewhere = ["https://example.com/update.json", "http://github.com/update.json", "https://github.com.example.com/x"];
    for (const location of elsewhere) {
      const { updater } = studio({ parts: { fetch: async () => new Response(null, { status: 302, headers: { location } }) } });
      expect((await updater.act("check")).error).toMatch(/not GitHub/);
    }
  });

  it("without a key it only tells, and links to the page", async () => {
    const { updater, parts, requests } = studio({ feed: feed("2.5.0", {}, stranger), answers: [true, true], parts: { keys: [] } });
    expect(await updater.act("check")).toMatchObject({ state: "available", newVersion: "2.5.0", canInstall: false });
    await expect(updater.act("download")).rejects.toThrow(/release page/);
    await updater.act("install");
    await updater.act("page");
    expect(parts.openPage).toHaveBeenCalledWith("https://github.com/kherrera6219/thestudio/releases/tag/v2.5.0");
    expect(requests.every(({ url }) => url.endsWith("update.json"))).toBe(true);
    expect(parts.runInstaller).not.toHaveBeenCalled();
  });
});

describe("installing", () => {
  it("asks before the download and again before the installer runs", async () => {
    const { updater, parts, requests, downloaded, file } = studio({ feed: feed("2.5.0"), answers: [false, true, false, true] });
    await updater.act("check");
    await updater.act("download");
    expect(requests.some(({ url }) => url.endsWith(".exe"))).toBe(false);
    expect(await downloaded()).toMatchObject({ state: "ready", error: null });
    await updater.act("install");
    expect(parts.runInstaller).not.toHaveBeenCalled();
    await updater.act("install");
    expect(parts.runInstaller).toHaveBeenCalledWith(file);
    expect(updater.status().error).toBeNull();
  });

  it.each([
    ["was changed", Buffer.from(INSTALLER).fill("x", 0, 5)],
    ["is longer", Buffer.concat([INSTALLER, Buffer.from("more")])],
    ["is cut off", INSTALLER.subarray(0, 100)],
  ])("throws a download away that %s", async (_case, bytes) => {
    const { updater, downloaded, file } = studio({ feed: feed("2.5.0"), file: bytes, answers: [true] });
    await updater.act("check");
    expect(await downloaded()).toMatchObject({ state: "available", error: expect.any(String) as string });
    expect(fs.readdirSync(path.dirname(file))).toEqual([]);
  });

  it("does not run a file that was changed after the download", async () => {
    const { updater, parts, downloaded, file } = studio({ feed: feed("2.5.0"), answers: [true, true] });
    await updater.act("check");
    await downloaded();
    fs.writeFileSync(file, Buffer.from(INSTALLER).fill("x", 0, 5));
    expect(await updater.act("install")).toMatchObject({ state: "available", error: expect.stringMatching(/changed/) as string });
    expect(parts.runInstaller).not.toHaveBeenCalled();
    expect(fs.existsSync(file)).toBe(false);
  });

  it("does not begin a download that would fill the disk", async () => {
    const { updater, requests, downloaded } = studio({ feed: feed("2.5.0"), answers: [true], parts: { freeBytes: () => 10 } });
    await updater.act("check");
    expect((await downloaded()).error).toMatch(/disk space/);
    expect(requests.some(({ url }) => url.endsWith(".exe"))).toBe(false);
  });
});

it("orders versions, a release candidate before its release", () => {
  const ordered = ["2.4.0-rc.2", "2.4.0-rc.10", "2.4.0", "2.4.1", "2.10.0", "10.0.0"];
  expect([...ordered].reverse().sort(compareVersions)).toEqual(ordered);
});

it("has only usable public keys", () => {
  for (const key of updateKeys.keys as string[]) expect(Buffer.from(key, "base64")).toHaveLength(32);
});

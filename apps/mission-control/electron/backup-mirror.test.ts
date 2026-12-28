// @vitest-environment node
import { createHash } from "crypto";
import fs from "fs";
import os from "os";
import path from "path";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { BackupMirror, copiesToKeep, type MirrorOptions } from "./backup-mirror";

const DAY = 86_400_000;
const START = Date.UTC(2026, 11, 1, 9);
const sha = (text: string) => createHash("sha256").update(text).digest("hex");

let root: string;
let source: string;
let drive: string;
let now: number;
let lines: string[];

const target = () => path.join(drive, "theStudio backups");
const pooled = (at: string, text: string) => path.join(at, "media-pool", sha(text).slice(0, 2), sha(text));
const read = (file: string) => fs.readFileSync(file, "utf-8");
const write = (file: string, text: string) => {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, text);
};
/** Every file under a folder, with its contents. */
const contents = (folder: string) =>
  Object.fromEntries(
    fs.readdirSync(folder, { recursive: true, withFileTypes: true })
      .filter((entry) => entry.isFile())
      .map((entry) => path.join(entry.parentPath, entry.name))
      .map((file) => [path.relative(folder, file).replaceAll("\\", "/"), read(file)]),
  );

/** A backup like the orchestrator makes, `day` days after the start. */
function backup(day: number, media: string[], over: { at?: string; format?: number; scheduled?: boolean } = {}): string {
  const at = over.at ?? source;
  const made = new Date(START + day * DAY);
  const stamp = made.toISOString().replace(/[-:]/g, "").replace("T", "-").slice(0, 15);
  const name = `studio-backup-${stamp}`;
  const rows = `rows of day ${day}`;
  write(path.join(at, name, "database", "productions.copy"), rows);
  const listed = media.map((text, index) => {
    const file = `00000${index + 1}`;
    write(over.format === 1 ? path.join(at, name, "media", file) : pooled(at, text), text);
    return { key: text, bytes: text.length, sha256: sha(text), ...(over.format === 1 ? { file } : {}) };
  });
  write(path.join(at, name, "manifest.json"), JSON.stringify({
    format: over.format ?? 2,
    created_at: made.toISOString(),
    scheduled: over.scheduled ?? true,
    database: { tables: [{ table: "productions", bytes: rows.length, sha256: sha(rows) }] },
    media: listed,
  }));
  return name;
}

const mirror = (over: Partial<MirrorOptions> = {}) =>
  new BackupMirror({
    stateFile: path.join(root, "second-copy.json"), source,
    now: () => now, freeBytes: async () => 1e12, log: (line) => lines.push(line), ...over,
  });

async function chosen(over: Partial<MirrorOptions> = {}): Promise<BackupMirror> {
  const made = mirror(over);
  await made.choose(drive);
  await made.copyNow();
  return made;
}

// These write and read real files, and Windows checks every new one for viruses.
vi.setConfig({ testTimeout: 20_000 });

beforeEach(() => {
  root = fs.mkdtempSync(path.join(os.tmpdir(), "second-copy-"));
  source = path.join(root, "pc", "backups");
  drive = path.join(root, "drive");
  fs.mkdirSync(source, { recursive: true });
  fs.mkdirSync(drive);
  now = START;
  lines = [];
});
afterEach(() => fs.rmSync(root, { recursive: true, force: true }));

describe("copying", () => {
  it("copies whole backups of both formats, and then only what is new", async () => {
    const old = backup(0, ["clip"], { format: 1, scheduled: false });
    const first = backup(1, ["clip", "score"]);
    const second = await chosen();
    expect(await second.status()).toMatchObject({ state: "ok", copies: 2, onlyThere: 0, error: null });
    for (const name of [old, first]) {
      expect(contents(path.join(target(), name))).toEqual(contents(path.join(source, name)));
    }
    expect(read(pooled(target(), "score"))).toBe("score");

    const before = fs.statSync(pooled(target(), "clip")).mtimeMs;
    const next = backup(2, ["clip", "score", "new clip"]);
    now += DAY;
    await second.tick();
    expect(read(pooled(target(), "new clip"))).toBe("new clip");
    expect(fs.existsSync(path.join(target(), next, "manifest.json"))).toBe(true);
    expect(fs.statSync(pooled(target(), "clip")).mtimeMs).toBe(before);
    expect((await second.status()).newestAt).toBe(new Date(START + 2 * DAY).toISOString());
    // Nothing half written is left, and it is remembered after a restart.
    expect(Object.keys(contents(target())).filter((file) => file.includes(".partial"))).toEqual([]);
    expect(await mirror().status()).toMatchObject({ folder: target(), state: "ok", copies: 3 });
  });

  it("goes on when the drive is back, and never writes where the drive was", async () => {
    const second = await chosen();
    backup(1, ["clip"]);
    fs.renameSync(drive, `${drive}-unplugged`);
    await second.tick();
    await second.copyNow();
    expect(await second.status()).toMatchObject({ state: "away", error: null });
    // Another drive now has the letter: it lacks the mark, so it is left alone.
    fs.mkdirSync(target(), { recursive: true });
    await second.copyNow();
    expect(contents(drive)).toEqual({});
    fs.rmSync(drive, { recursive: true });
    fs.renameSync(`${drive}-unplugged`, drive);
    await second.tick();
    expect(await second.status()).toMatchObject({ state: "ok", copies: 1 });
  });

  it("a drive pulled out in the middle is no failure, and a half copy is never counted", async () => {
    backup(1, ["one", "two", "three"]);
    const pulled = await chosen({
      freeBytes: async () => {
        // Between the check and the copying.
        fs.renameSync(target(), `${target()}-gone`);
        return 1e12;
      },
    });
    expect(await pulled.status()).toMatchObject({ state: "away", error: null });
    fs.renameSync(`${target()}-gone`, target());
    expect((await pulled.status()).copies).toBe(0);
    await mirror().copyNow();
    expect(await mirror().status()).toMatchObject({ copies: 1 });
  });

  it("says when the drive is full, waits before it tries again, and leaves nothing behind", async () => {
    backup(1, ["clip"]);
    let room = 5;
    const second = await chosen({ freeBytes: async () => room });
    const full = await second.status();
    expect(full).toMatchObject({ state: "failed", copies: 0, lastOkAt: null });
    expect(full.error).toContain("not enough room");
    expect(Object.keys(contents(target())).filter((file) => /media-pool|studio-/.test(file))).toEqual([]);
    room = 1e12;
    await second.tick();
    expect((await second.status()).state).toBe("failed");
    now += DAY / 24;
    await second.tick();
    expect(await second.status()).toMatchObject({ state: "ok", error: null, copies: 1 });
  });

  it.skipIf(!fs.existsSync("/dev/full"))("reports a disk that fills up while it writes", async () => {
    backup(1, ["clip"]);
    fs.mkdirSync(path.dirname(pooled(target(), "clip")), { recursive: true });
    fs.symlinkSync("/dev/full", `${pooled(target(), "clip")}.partial`);
    const status = await (await chosen()).status();
    expect(status.error).toContain("The drive is full");
    expect(fs.existsSync(pooled(target(), "clip"))).toBe(false);
  });

  it("does not copy a file that is damaged on this PC, and still copies the other backups", async () => {
    const good = backup(1, ["clip"]);
    const bad = backup(2, ["clip", "score"]);
    write(pooled(source, "score"), "SCORE");
    const status = await (await chosen()).status();
    expect(status.state).toBe("failed");
    expect(status.error).toContain("damaged where it was copied from");
    expect(fs.existsSync(path.join(target(), good, "manifest.json"))).toBe(true);
    expect(fs.existsSync(path.join(target(), bad))).toBe(false);
  });

  it("finds a copy that went bad and replaces it", async () => {
    backup(1, ["clip", "score"]);
    const second = await chosen();
    write(pooled(target(), "clip"), "CLIP"); // the same size: only reading it shows
    write(pooled(target(), "score"), "sc"); // cut off
    now += 2 * DAY;
    await second.tick();
    expect(read(pooled(target(), "score"))).toBe("score");
    expect(read(pooled(target(), "clip"))).toBe("CLIP");
    now += 31 * DAY;
    await second.tick();
    expect(read(pooled(target(), "clip"))).toBe("clip");

    // Once this PC no longer has the file either, that is said.
    write(pooled(target(), "clip"), "CLIP");
    fs.rmSync(source, { recursive: true });
    backup(40, ["score"]);
    now += 31 * DAY;
    await second.tick();
    expect((await second.status()).error).toContain("older backup there can't be restored");
  });
});

describe("what stays and what goes", () => {
  it("keeps days, weeks and backups made by hand", () => {
    const copies = Array.from({ length: 100 }, (_, day) => ({ name: `s${day}`, createdAt: START - day * DAY, scheduled: true }));
    const kept = copies.filter((copy) => copiesToKeep(copies, new Set()).has(copy.name)).map((copy) => copy.name);
    expect(kept.slice(0, 7)).toEqual(["s0", "s1", "s2", "s3", "s4", "s5", "s6"]);
    const weekly = kept.slice(7).map((name) => Number(name.slice(1)));
    expect(weekly).toHaveLength(8);
    expect(weekly.slice(1).map((day, index) => day - weekly[index])).toEqual(Array(7).fill(7));
    const byHand = copies.map((copy) => ({ ...copy, scheduled: false }));
    expect([...copiesToKeep(byHand, new Set(["s50"]))].sort()).toEqual(["s0", "s1", "s2", "s3", "s4", "s50"]);
  });

  it("never deletes what it did not write", async () => {
    // Another PC's backup, its media, and a file of the person's own.
    const others = target();
    write(path.join(others, "theStudio second copy.json"), "{}");
    const theirs = backup(-300, ["their clip"], { at: others });
    write(path.join(others, "holiday.jpg"), "photo");
    write(pooled(others, "unknown"), "unknown");
    const kept = contents(others);

    // Three months, with a backup every day only at the end: each one is really written and read.
    for (let day = 0; day < 100; day += day < 90 ? 3 : 1) backup(day, [`clip ${day}`, "always"]);
    now = START + 100 * DAY;
    const second = await chosen();
    expect((await second.status()).copies).toBe(7 + 8 + 1);
    expect(contents(others)).toMatchObject(kept);
    expect(fs.existsSync(path.join(others, theirs, "manifest.json"))).toBe(true);
    const media = Object.keys(contents(path.join(others, "media-pool")));
    expect(media).toHaveLength(7 + 8 + "always,their clip,unknown".split(",").length);

    // This PC lost every backup: the copies stay all the same.
    fs.rmSync(source, { recursive: true });
    now += 30 * DAY;
    await second.copyNow();
    expect((await second.status()).copies).toBe(7 + 8 + 1);
  });

  it("deletes no media while a backup there can't be read", async () => {
    for (let day = 0; day < 100; day += 20) backup(day, [`clip ${day}`]);
    const second = await chosen();
    const damaged = path.join(target(), "studio-backup-20200101-000000", "manifest.json");
    write(damaged, "{");
    fs.rmSync(source, { recursive: true });
    for (let day = 100; day < 120; day += 1) backup(day, []);
    for (let week = 0; week < 9; week += 1) backup(120 + 7 * week, []);
    await second.copyNow();
    expect(fs.existsSync(pooled(target(), "clip 0"))).toBe(true);
    fs.rmSync(path.dirname(damaged), { recursive: true });
    await second.copyNow();
    expect(fs.existsSync(pooled(target(), "clip 0"))).toBe(false);
  });
});

describe("after the PC is lost", () => {
  it("brings the backups to a new PC, whole", async () => {
    const names = [backup(1, ["clip"], { format: 1 }), backup(2, ["clip", "score"])];
    await chosen();
    const before = contents(source);
    // A new PC: no backups, no settings, only the drive.
    fs.rmSync(source, { recursive: true });
    fs.rmSync(path.join(root, "second-copy.json"));
    const fresh = mirror();
    await fresh.choose(target()); // the folder itself, or the one it is in
    await fresh.copyNow();
    expect(await fresh.status()).toMatchObject({ copies: 2, onlyThere: 2, folder: target() });
    await fresh.bringBack();
    expect(contents(source)).toEqual(before);
    expect(await fresh.status()).toMatchObject({ onlyThere: 0, broughtBack: 2, error: null });
    expect(fs.readdirSync(source).filter((name) => name.startsWith("studio-")).sort()).toEqual(names);
  });

  it("refuses a manifest that points outside, and a damaged file", async () => {
    const second = await chosen();
    const name = backup(1, ["clip"], { at: target() });
    const manifest = path.join(target(), name, "manifest.json");
    const good = read(manifest);
    for (const bad of [good.replace('"productions"', '"../../evil"'), good.replaceAll(sha("clip"), "../../../evil")]) {
      write(manifest, bad);
      await second.bringBack();
      expect(fs.readdirSync(source)).toEqual([]);
    }
    write(manifest, good);
    write(pooled(target(), "clip"), "CLIP");
    await second.bringBack();
    expect((await second.status()).error).toContain("damaged where it was copied from");
    expect(fs.existsSync(path.join(source, name))).toBe(false);
  });
});

describe("choosing and reminding", () => {
  it("refuses the backup folder itself and one it can't write to", async () => {
    const second = mirror();
    await expect(second.choose(source)).rejects.toThrow("already in that folder");
    write(path.join(root, "a file"), "");
    await expect(second.choose(path.join(root, "a file"))).rejects.toThrow("can't write to that folder");
    expect((await second.status()).state).toBe("none");
  });

  it("counts the days without a copy, until the person wants none", async () => {
    const second = mirror();
    expect(await second.status()).toMatchObject({ state: "none", overdueDays: 0, declined: false });
    now += 8 * DAY;
    expect((await second.status()).overdueDays).toBe(8);
    await second.decline();
    expect((await second.status()).declined).toBe(true);

    backup(1, []);
    await second.choose(drive);
    await second.copyNow();
    expect(await second.status()).toMatchObject({ overdueDays: 0, declined: false });
    fs.renameSync(drive, `${drive}-unplugged`);
    now += 9 * DAY;
    await second.tick();
    expect(await second.status()).toMatchObject({ state: "away", overdueDays: 9 });
    fs.renameSync(`${drive}-unplugged`, drive);
    await second.forget();
    expect(await second.status()).toMatchObject({ state: "none", folder: null, declined: true });
    expect(fs.existsSync(path.join(target(), "theStudio second copy.json"))).toBe(true);
  });
});

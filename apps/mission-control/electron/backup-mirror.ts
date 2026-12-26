/**
 * The second copy of the backups, in a place the person chose: another drive, or a folder
 * that a sync program sends to the cloud.
 *
 * The orchestrator writes backups to one folder on this PC. This copies them on, and only
 * what is new. Every file is checked against the backup's own manifest while it is read and
 * again after it was written, gets its name only then, and a backup counts as copied only
 * when all of it is there. A drive that is not plugged in is no error: copying goes on when
 * it is back.
 *
 * In the chosen folder it makes one folder of its own with a mark in it. Without that mark it
 * writes nothing (the drive's letter may be another drive by now), and it deletes only what
 * its own list says it wrote.
 */
import { createHash, randomUUID } from "crypto";
import fs from "fs";
import path from "path";

import type { BackupMirrorStatus } from "../app/lib/electron-bridge";

const FOLDER = "theStudio backups";
const MARK = "theStudio second copy.json";
const POOL = "media-pool";
const NAME = /^studio-(?:backup|before-restore|before-update)-\d{8}-\d{6}$/;
const SHA256 = /^[0-9a-f]{64}$/;
const TABLE = /^[a-z_][a-z0-9_]*$/;
const HOUR = 3_600_000;
const DAY = 24 * HOUR;
const OVERDUE = 7 * DAY;
const RETRY = HOUR / 2;
/** Copied files are read again after a while, a little at a time: drives do lose data. */
const RECHECK_AFTER = 30 * DAY;
const RECHECK_BYTES = 500_000_000;
const SPARE_BYTES = 100_000_000;
const KEEP_DAILY = 7;
const KEEP_WEEKLY = 8;
const KEEP_OTHER = 5;

type StoredFile = { rel: string; sha256: string; bytes: number };
type Backup = { name: string; createdAt: number; scheduled: boolean; files: StoredFile[] };
type State = {
  id: string;
  since: number;
  folder: string | null;
  lastOkAt: number | null;
  newestAt: number | null;
  error: string | null;
  errorAt: number | null;
  declined: boolean;
};
/** What this installation wrote, and when it last read a file and found it right. */
type Written = { backups: string[]; files: string[]; checked: Record<string, number> };

export type MirrorOptions = {
  /** Where this app's settings about the second copy are kept. */
  stateFile: string;
  /** The orchestrator's backup folder. */
  source: string;
  log?: (line: string) => void;
  now?: () => number;
  freeBytes?: (folder: string) => Promise<number>;
};

/** Something a person can act on; the text is shown to them. */
class MirrorProblem extends Error {}

const exists = (file: string) => fs.promises.access(file).then(() => true, () => false);
const gigabytes = (bytes: number) => `${(bytes / 1e9).toFixed(1)} GB`;
const code = (error: unknown) => (error as NodeJS.ErrnoException | null)?.code ?? "";

async function writeWhole(file: string, text: string): Promise<void> {
  const partial = `${file}.partial`;
  await fs.promises.writeFile(partial, text, { encoding: "utf-8", flush: true });
  await fs.promises.rename(partial, file);
}

async function readJson(file: string): Promise<unknown> {
  try {
    return JSON.parse(await fs.promises.readFile(file, "utf-8"));
  } catch {
    return null;
  }
}

async function freeBytes(folder: string): Promise<number> {
  const { bavail, bsize } = await fs.promises.statfs(folder);
  return bavail * bsize;
}

async function digest(file: string): Promise<string> {
  const hash = createHash("sha256");
  for await (const block of fs.createReadStream(file, { highWaterMark: 1 << 20 })) hash.update(block as Buffer);
  return hash.digest("hex");
}

async function sizeOf(file: string): Promise<number | null> {
  return fs.promises.stat(file).then((found) => found.size, () => null);
}

type ManifestItem = { table?: unknown; file?: unknown; sha256?: unknown; bytes?: unknown };
type Manifest = {
  format?: number; created_at?: string; scheduled?: boolean; database?: { tables?: ManifestItem[] }; media?: ManifestItem[];
};

/** Where a backup keeps one table, or null for a name that is not a table's. */
function tablePath(name: string, { table }: ManifestItem): string | null {
  return TABLE.test(String(table)) ? `${name}/database/${String(table)}.copy` : null;
}

/** Where a backup keeps one media file: numbered in its own folder, or since format 2 by its content. */
function mediaPath(name: string, format: number, { file, sha256 }: ManifestItem): string | null {
  if (format === 2) return `${POOL}/${String(sha256).slice(0, 2)}/${String(sha256)}`;
  return /^\d{1,12}$/.test(String(file)) ? `${name}/media/${String(file)}` : null;
}

function storedFile(rel: string | null, { sha256, bytes }: ManifestItem): StoredFile | null {
  if (rel === null || !SHA256.test(String(sha256)) || typeof bytes !== "number") return null;
  return { rel, sha256: String(sha256), bytes };
}

/**
 * One backup as its manifest describes it, or null when it can't be read. Names in it become
 * paths, so anything that could lead elsewhere makes the backup unreadable.
 */
async function readBackup(root: string, name: string): Promise<Backup | null> {
  const manifest = (await readJson(path.join(root, name, "manifest.json"))) as Manifest | null;
  const { format, media, database, scheduled } = manifest ?? {};
  const createdAt = Date.parse(manifest?.created_at ?? "");
  const tables = database?.tables;
  if (Number.isNaN(createdAt) || !Array.isArray(tables) || !Array.isArray(media)) return null;
  if (format !== 1 && format !== 2) return null;
  const found = [
    ...tables.map((item) => storedFile(tablePath(name, item), item)),
    ...media.map((item) => storedFile(mediaPath(name, format, item), item)),
  ];
  const files = found.filter((file) => file !== null);
  return files.length === found.length ? { name, createdAt, scheduled: scheduled === true, files } : null;
}

/** The whole backups in a folder, newest first, and whether some could not be read. */
async function listBackups(root: string): Promise<{ backups: Backup[]; unreadable: number }> {
  const names = (await fs.promises.readdir(root).catch(() => [] as string[])).filter((name) => NAME.test(name));
  const read = await Promise.all(names.map((name) => readBackup(root, name)));
  const backups = read.filter((backup) => backup !== null).sort((a, b) => b.createdAt - a.createdAt);
  return { backups, unreadable: names.length - backups.length };
}

/** Monday of the week a day is in, as a day number. */
const week = (day: number) => day - ((day + 3) % 7);

/** Which copies stay: days and weeks like on the PC, and the backups made by hand. */
export function copiesToKeep(copies: Pick<Backup, "name" | "createdAt" | "scheduled">[], onThisPc: Set<string>): Set<string> {
  const newestFirst = [...copies].sort((a, b) => b.createdAt - a.createdAt);
  const days = new Map<number, string>();
  const weeks = new Map<number, string>();
  for (const { name, createdAt } of newestFirst.filter((copy) => copy.scheduled)) {
    const day = Math.floor(createdAt / DAY);
    if (!days.has(day)) days.set(day, name);
    if (!weeks.has(week(day))) weeks.set(week(day), name);
  }
  const daily = [...days.values()].slice(0, KEEP_DAILY);
  const others = newestFirst.filter((copy) => !copy.scheduled).map((copy) => copy.name);
  return new Set([
    ...daily,
    ...[...weeks.values()].filter((name) => !daily.includes(name)).slice(0, KEEP_WEEKLY),
    ...others.filter((name) => onThisPc.has(name)),
    ...others.slice(0, KEEP_OTHER),
  ]);
}

const inside = (parent: string, child: string) => {
  const rel = path.relative(parent, child);
  return rel === "" || (!rel.startsWith("..") && !path.isAbsolute(rel));
};

export class BackupMirror {
  private readonly now: () => number;
  private readonly free: (folder: string) => Promise<number>;
  private readonly log: (line: string) => void;
  private loaded: Promise<State> | null = null;
  private saving: Promise<void> = Promise.resolve();
  private work: Promise<void> | null = null;
  private doing: "copying" | "bringing_back" | null = null;
  private progress = { done: 0, total: 0 };
  private broughtBack: number | null = null;

  constructor(private readonly options: MirrorOptions) {
    this.now = options.now ?? (() => Date.now());
    this.free = options.freeBytes ?? freeBytes;
    this.log = options.log ?? (() => undefined);
  }

  // ── What is known ─────────────────────────────────────────────────────────

  private state(): Promise<State> {
    this.loaded ??= (async () => {
      const saved = ((await readJson(this.options.stateFile)) ?? {}) as Partial<State>;
      const state: State = {
        id: randomUUID(), since: this.now(), folder: null, lastOkAt: null, newestAt: null,
        error: null, errorAt: null, declined: false, ...saved,
      };
      if (!saved.id) {
        await fs.promises.mkdir(path.dirname(this.options.stateFile), { recursive: true });
        await writeWhole(this.options.stateFile, JSON.stringify(state));
      }
      return state;
    })();
    // A full disk now must not stop every later try.
    this.loaded.catch(() => { this.loaded = null; });
    return this.loaded;
  }

  /** Note how work ended, unless the person has chosen another place meanwhile. */
  private async saveFor(folder: string | null, change: Partial<State>): Promise<void> {
    if ((await this.state()).folder === folder) await this.save(change);
  }

  private async save(change: Partial<State>): Promise<void> {
    const state = Object.assign(await this.state(), change);
    this.saving = this.saving.catch(() => undefined).then(() => writeWhole(this.options.stateFile, JSON.stringify(state)));
    await this.saving;
  }

  private isThere(folder: string): Promise<boolean> {
    return exists(path.join(folder, MARK));
  }

  async status(): Promise<BackupMirrorStatus> {
    const state = await this.state();
    const there = state.folder !== null && (await this.isThere(state.folder));
    const copies = there ? (await listBackups(state.folder!)).backups : [];
    const here = new Set((await listBackups(this.options.source)).backups.map((backup) => backup.name));
    const settled = !state.folder ? "none" : !there ? "away" : state.error ? "failed" : "ok";
    const lastSafe = state.lastOkAt ?? state.since;
    return {
      folder: state.folder,
      state: this.doing ?? settled,
      lastOkAt: state.lastOkAt ? new Date(state.lastOkAt).toISOString() : null,
      newestAt: state.newestAt ? new Date(state.newestAt).toISOString() : null,
      error: state.error,
      overdueDays: this.now() - lastSafe > OVERDUE ? Math.floor((this.now() - lastSafe) / DAY) : 0,
      declined: state.declined,
      copies: copies.length,
      onlyThere: copies.filter((copy) => !here.has(copy.name)).length,
      broughtBack: this.broughtBack,
      progress: this.doing && this.progress.total ? Math.min(1, this.progress.done / this.progress.total) : null,
    };
  }

  // ── What a person asks for ────────────────────────────────────────────────

  /** Use a folder for the second copy, and start copying. Throws when it can't be used. */
  async choose(chosen: string): Promise<void> {
    const folder = (await this.isThere(chosen)) ? chosen : path.join(chosen, FOLDER);
    const source = path.resolve(this.options.source);
    if (inside(source, path.resolve(folder)) || inside(path.resolve(folder), source)) {
      throw new MirrorProblem("The backups are already in that folder. Choose one on another drive, or one that is synced.");
    }
    try {
      await fs.promises.mkdir(folder, { recursive: true });
      if (!(await this.isThere(folder))) {
        const text = "theStudio keeps a second copy of its backups in this folder. Without this file it stops doing that.";
        await writeWhole(path.join(folder, MARK), JSON.stringify({ about: text }, null, 2));
      }
    } catch (error) {
      throw new MirrorProblem(`theStudio can't write to that folder (${code(error) || String(error)}).`);
    }
    await this.save({
      folder, since: this.now(), lastOkAt: null, newestAt: null, error: null, errorAt: null, declined: false,
    });
    this.log(`second copy of the backups: ${folder}`);
    void this.copyNow();
  }

  /** Stop making a second copy. What is there stays. */
  async forget(): Promise<void> {
    await this.save({ folder: null, lastOkAt: null, newestAt: null, error: null, errorAt: null, declined: true });
  }

  /** The person wants no second copy, and no reminders. */
  async decline(): Promise<void> {
    await this.save({ declined: true });
  }

  copyNow(): Promise<void> {
    return this.alone("copying", (state) => this.copy(state));
  }

  /** Copy the backups that only the second place has to this PC, for a restore. */
  bringBack(): Promise<void> {
    return this.alone("bringing_back", async (state) => {
      const { source } = this.options;
      await fs.promises.mkdir(source, { recursive: true });
      const here = new Set((await listBackups(source)).backups.map((backup) => backup.name));
      const missing = (await listBackups(state.folder!)).backups.filter((backup) => !here.has(backup.name));
      await this.expect(missing, source);
      let count = 0;
      for (const backup of missing) {
        // Not ".partial": the orchestrator clears those away as its own.
        await this.copyBackup(backup, state.folder!, source, `incoming-${backup.name}.part`);
        count += 1;
      }
      this.broughtBack = count;
      await this.saveFor(state.folder, { error: null, errorAt: null });
    });
  }

  /** Called every minute: copies when there is something new and the place is there. */
  async tick(): Promise<void> {
    const state = await this.state();
    if (this.work || !state.folder || !(await this.isThere(state.folder))) return;
    if (state.errorAt && this.now() - state.errorAt < RETRY) return;
    const { backups } = await listBackups(this.options.source);
    const copied = await Promise.all(backups.map((b) => exists(path.join(state.folder!, b.name, "manifest.json"))));
    const checkedToday = state.lastOkAt !== null && this.now() - state.lastOkAt < DAY - 2 * HOUR;
    if (copied.every(Boolean) && (checkedToday || !backups.length)) return;
    await this.copyNow();
  }

  /** One piece of work at a time; what goes wrong is kept for the person to see. */
  private alone(doing: "copying" | "bringing_back", work: (state: State) => Promise<void>): Promise<void> {
    this.work ??= (async () => {
      // As it is now: a person may choose another place while this one is copied to.
      const state = { ...(await this.state()) };
      if (!state.folder || !(await this.isThere(state.folder))) return;
      this.doing = doing;
      this.broughtBack = null;
      this.progress = { done: 0, total: 0 };
      try {
        await work(state);
      } catch (error) {
        if (!(await this.isThere(state.folder))) {
          this.log("the second copy's drive went away; it goes on when that is back");
          return;
        }
        this.log(`the second copy failed: ${error instanceof Error ? error.message : String(error)}`);
        await this.saveFor(state.folder, { error: this.explain(error), errorAt: this.now() });
      }
    })().catch((error) => this.log(`the second copy's record could not be saved: ${String(error)}`)).finally(() => {
      this.work = null;
      this.doing = null;
    });
    return this.work;
  }

  private explain(error: unknown): string {
    if (error instanceof MirrorProblem) return error.message;
    if (code(error) === "ENOSPC") return "The drive is full. Make room on it, or choose another place.";
    return `A file could not be copied (${code(error) || String(error)}).`;
  }

  // ── Copying ───────────────────────────────────────────────────────────────

  private listFile(state: State): string {
    return path.join(state.folder!, `written by ${state.id}.json`);
  }

  private async written(state: State): Promise<Written> {
    return { backups: [], files: [], checked: {}, ...((await readJson(this.listFile(state))) as Partial<Written> | null) };
  }

  private async copy(state: State): Promise<void> {
    const target = state.folder!;
    const { backups } = await listBackups(this.options.source);
    const written = await this.written(state);
    const there = new Set((await listBackups(target)).backups.map((backup) => backup.name));
    const missing = backups.filter((backup) => !there.has(backup.name));
    let problem: unknown = null;
    const save = () => writeWhole(this.listFile(state), JSON.stringify(written));
    try {
      await this.expect(missing, target);
    } catch (error) {
      await this.prune(state, written, new Set(backups.map((backup) => backup.name)));
      await save();
      await this.expect(missing, target).catch(() => { throw error; });
    }
    for (const backup of missing) {
      try {
        // On the list before it is written, so a copy that broke off can be cleared away.
        const fresh = await Promise.all(
          backup.files.map(async ({ rel }) => (written.files.includes(rel) || (await exists(path.join(target, rel))) ? "" : rel)),
        );
        written.backups = [...new Set([...written.backups, backup.name])];
        written.files = [...new Set([...written.files, ...fresh.filter((rel) => rel.startsWith(`${POOL}/`))])];
        await save();
        await this.copyBackup(backup, this.options.source, target, `${backup.name}.partial`, written.checked);
        await save();
      } catch (error) {
        // The orchestrator may have removed this old backup meanwhile. Otherwise the next
        // ones still get their copy, and the first thing that went wrong is reported.
        if (!(await exists(path.join(this.options.source, backup.name)))) continue;
        if (code(error) === "ENOSPC" || !(await this.isThere(target))) throw error;
        problem ??= error;
      }
    }
    problem = (await this.recheck(target, written)) ?? problem;
    await this.prune(state, written, new Set(backups.map((backup) => backup.name)));
    await save();
    if (problem) throw problem;
    await this.saveFor(target, { lastOkAt: this.now(), newestAt: backups[0]?.createdAt ?? state.newestAt, error: null, errorAt: null });
    if (missing.length) this.log(`second copy: ${missing.length} backup(s) copied`);
  }

  /** Set the progress bar's end, and refuse before writing when it will not fit. */
  private async expect(backups: Backup[], to: string): Promise<void> {
    const needed = new Map<string, number>();
    for (const file of backups.flatMap((backup) => backup.files)) {
      if ((await sizeOf(path.join(to, file.rel))) !== file.bytes) needed.set(file.rel, file.bytes);
    }
    const total = [...needed.values()].reduce((sum, bytes) => sum + bytes, 0);
    this.progress = { done: 0, total };
    const free = await this.free(to);
    if (total && total + SPARE_BYTES > free) {
      throw new MirrorProblem(
        `There is not enough room: the backups need ${gigabytes(total)} and ${gigabytes(free)} is free. ` +
          "Make room, or choose another place.",
      );
    }
  }

  /** Copy one backup: shared media first, its own files into a folder that gets its name last. */
  private async copyBackup(
    backup: Backup, from: string, to: string, partial: string, checked: Record<string, number> = {},
  ): Promise<void> {
    const own = `${backup.name}/`;
    for (const file of backup.files) {
      const shared = !file.rel.startsWith(own);
      const place = path.join(to, shared ? file.rel : path.join(partial, file.rel.slice(own.length)));
      // A file already there is read once, and then again only now and then (`recheck`).
      const known = shared && checked[file.rel] !== undefined;
      const right = (await sizeOf(place)) === file.bytes && (known || (await digest(place)) === file.sha256);
      if (!right) await this.copyFile(path.join(from, file.rel), place, file);
      if (!known) checked[file.rel] = this.now();
    }
    const folder = path.join(to, partial);
    await fs.promises.mkdir(folder, { recursive: true });
    await writeWhole(
      path.join(folder, "manifest.json"),
      await fs.promises.readFile(path.join(from, backup.name, "manifest.json"), "utf-8"),
    );
    const place = path.join(to, backup.name);
    // One by that name that can't be read is kept: this app may not have made it.
    if (await exists(place)) await fs.promises.rename(place, `${place}.damaged-${this.now()}`);
    await fs.promises.rename(folder, place);
  }

  /** Copy one file under a name of its own, read it back, and only then give it its name. */
  private async copyFile(from: string, to: string, file: StoredFile): Promise<void> {
    await fs.promises.mkdir(path.dirname(to), { recursive: true });
    const partial = `${to}.partial`;
    const hash = createHash("sha256");
    const out = await fs.promises.open(partial, "w");
    try {
      for await (const block of fs.createReadStream(from, { highWaterMark: 1 << 20 })) {
        hash.update(block as Buffer);
        await out.writeFile(block as Buffer);
        this.progress.done += (block as Buffer).length;
      }
      await out.sync();
      await out.close();
      if (hash.digest("hex") !== file.sha256) {
        throw new MirrorProblem(`A backup is damaged where it was copied from (${file.rel}), so that file was not copied.`);
      }
      if ((await digest(partial)) !== file.sha256) {
        throw new MirrorProblem("The drive did not keep what was written to it. Check the drive, or choose another place.");
      }
      await fs.promises.rename(partial, to);
    } catch (error) {
      await out.close().catch(() => undefined);
      await fs.promises.rm(partial, { force: true }).catch(() => undefined);
      throw error;
    }
  }

  /** Read some older copies again. A damaged one is replaced while this PC still has the file. */
  private async recheck(target: string, written: Written): Promise<unknown> {
    const files = new Map((await listBackups(target)).backups.flatMap((b) => b.files.map((f) => [f.rel, f] as const)));
    for (const rel of Object.keys(written.checked)) if (!files.has(rel)) delete written.checked[rel];
    const oldest = [...files.values()].sort((a, b) => (written.checked[a.rel] ?? 0) - (written.checked[b.rel] ?? 0));
    let left = RECHECK_BYTES;
    let problem: unknown = null;
    for (const file of oldest) {
      const place = path.join(target, file.rel);
      const due = this.now() - (written.checked[file.rel] ?? 0) > RECHECK_AFTER;
      if ((await sizeOf(place)) === file.bytes) {
        if (!due || left <= 0) continue;
        left -= file.bytes;
        written.checked[file.rel] = this.now();
        if ((await digest(place)) === file.sha256) continue;
      }
      this.log(`second copy: ${file.rel} is damaged; copying it again`);
      try {
        await this.copyFile(path.join(this.options.source, file.rel), place, file);
      } catch (error) {
        if (code(error) === "ENOSPC") throw error;
        delete written.checked[file.rel];
        problem ??= new MirrorProblem(
          "A file in the second copy is damaged and this PC no longer has it, so an older backup there can't be restored. Newer ones are fine.",
        );
      }
    }
    return problem;
  }

  /** Remove old copies and media no copy needs, but only what this installation wrote. */
  private async prune(state: State, written: Written, onThisPc: Set<string>): Promise<void> {
    const target = state.folder!;
    const own = new Set(written.backups);
    const copies = (await listBackups(target)).backups.filter((backup) => own.has(backup.name));
    const keep = copiesToKeep(copies, onThisPc);
    for (const { name } of copies.filter((copy) => !keep.has(copy.name))) {
      const going = path.join(target, `${name}.partial`);
      await fs.promises.rm(going, { recursive: true, force: true });
      await fs.promises.rename(path.join(target, name), going);
      await fs.promises.rm(going, { recursive: true, force: true });
    }
    // Copies that broke off, of backups that are gone from this PC.
    for (const name of own) {
      if (NAME.test(name) && !onThisPc.has(name)) {
        await fs.promises.rm(path.join(target, `${name}.partial`), { recursive: true, force: true });
      }
    }
    const left = await listBackups(target);
    const names = new Set(left.backups.map((backup) => backup.name));
    written.backups = written.backups.filter((name) => names.has(name) || onThisPc.has(name));
    if (left.unreadable) return; // it may need any of the files
    const needed = new Set(left.backups.flatMap((backup) => backup.files.map((file) => file.rel)));
    const kept: string[] = [];
    for (const rel of written.files) {
      if (needed.has(rel)) kept.push(rel);
      else if (/^media-pool\/[0-9a-f]{2}\/[0-9a-f]{64}$/.test(rel)) await fs.promises.rm(path.join(target, rel), { force: true });
    }
    written.files = kept;
  }
}

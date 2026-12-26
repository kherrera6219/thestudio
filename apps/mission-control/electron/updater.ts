/**
 * Tells the person when there is a new version, and installs it only when they say so twice.
 *
 *   look    once a day: one request for a public file on GitHub, without anything about the
 *           person, the PC or this version. Off in Settings, no request is made at all.
 *   fetch   after the person agreed: the installer, checked against the signed size and sha256
 *   install after the person agreed again: checked once more, then Windows opens it
 *
 * What counts as genuine is in update-feed.ts. An older notice than one that was seen before is
 * refused too, or someone who controls the connection could hide a version that repairs a hole.
 * The services and the data follow at the next start (upgrade.ts), with their own way back.
 */
import { createHash } from "crypto";
import fs from "fs";
import path from "path";

import type { UpdateAction, UpdateStatus } from "../app/lib/electron-bridge";
import {
  FEED_URL, NoticeRefused, RELEASE_PAGE, compareVersions, installerUrl, readNotice, releasePage,
  type UpdateKeys, type UpdateNotice,
} from "./update-feed";

export type UpdaterParts = {
  version: string;
  /** An app built from source and a release are told apart on the screen. */
  release: boolean;
  dataDir: string;
  keys: UpdateKeys;
  fetch: (url: string, init: RequestInit) => Promise<Response>;
  ask: (question: { title: string; message: string; detail: string; yes: string }) => Promise<boolean>;
  notify: (title: string, body: string) => void;
  openPage: (url: string) => void;
  /** Whether a production is being worked on. */
  isBusy: () => Promise<boolean>;
  /** Opens the installer and quits the app. Returns why it could not. */
  runInstaller: (file: string) => Promise<string>;
  freeBytes: () => number;
  log: (line: string) => void;
  now?: () => number;
};

type Saved = { check: boolean; newest: string; told: string; checkedAt: string };

const DAY_MS = 24 * 60 * 60_000;
const ANSWER_MS = 20_000;
/** A download that stands still this long is given up. */
const STALLED_MS = 60_000;
const MAX_NOTICE_BYTES = 64_000;
const MAX_HOPS = 5;

/** Nothing to be had: no reason to bother anyone. `answered`: GitHub did, so not again today. */
class Offline extends Error {
  constructor(message: string, readonly answered = false) {
    super(message);
  }
}

const isGitHub = (url: URL) =>
  url.protocol === "https:" && (url.hostname === "github.com" || url.hostname.endsWith(".githubusercontent.com"));

async function digest(file: string): Promise<string> {
  const hash = createHash("sha256");
  for await (const block of fs.createReadStream(file)) hash.update(block as Buffer);
  return hash.digest("hex");
}

export class Updater {
  private state: UpdateStatus["state"] = "idle";
  private notice: UpdateNotice | null = null;
  private proven = false;
  private progress: number | null = null;
  private error: string | null = null;
  private readonly settingsFile: string;
  private readonly folder: string;

  constructor(private readonly parts: UpdaterParts) {
    this.settingsFile = path.join(parts.dataDir, "updates.json");
    this.folder = path.join(parts.dataDir, "updates");
  }

  status(): UpdateStatus {
    const { check, checkedAt } = this.saved();
    return {
      check, checkedAt: checkedAt || null, state: this.state, version: this.parts.version, release: this.parts.release,
      newVersion: this.notice?.version ?? null, canInstall: this.notice !== null && this.proven,
      progress: this.progress, error: this.error,
    };
  }

  async act(action: UpdateAction): Promise<UpdateStatus> {
    switch (action) {
      case "status": break;
      case "on": this.save({ check: true }); break;
      case "off": this.save({ check: false }); break;
      case "check": await this.look(true); break;
      case "page": this.parts.openPage(this.notice ? releasePage(this.notice.version) : RELEASE_PAGE); break;
      case "download": await this.download(); break;
      case "install": await this.install(); break;
      default: {
        const unknown: never = action;
        throw new Error(`unknown request ${String(unknown)}`);
      }
    }
    return this.status();
  }

  /** Called every now and then; looks once a day, and only when the person allows it. */
  async tick(): Promise<void> {
    const { check, checkedAt } = this.saved();
    const since = this.now() - Date.parse(checkedAt);
    if (check && !(since >= 0 && since < DAY_MS)) await this.look(false);
  }

  private async look(asked: boolean): Promise<void> {
    if (this.isWorking()) return;
    const before = this.state;
    this.state = "checking";
    this.error = null;
    try {
      const { notice, proven } = readNotice(await this.fetchNotice(), this.parts.keys);
      const saved = this.saved();
      if (proven && saved.newest && compareVersions(notice.version, saved.newest) < 0) {
        throw new NoticeRefused(`The update notice is older than one that was seen before (${saved.newest}), so it is ignored.`);
      }
      this.save({ checkedAt: new Date(this.now()).toISOString(), ...(proven ? { newest: notice.version } : {}) });
      if (compareVersions(notice.version, this.parts.version) <= 0) {
        [this.notice, this.proven, this.state] = [null, false, "current"];
        return;
      }
      [this.notice, this.proven] = [notice, proven];
      this.state = proven && (await this.isGenuine(this.fileOf(notice), notice)) ? "ready" : "available";
      if (saved.told !== notice.version) {
        this.save({ told: notice.version });
        this.parts.notify(
          `theStudio ${notice.version} is available`,
          "Nothing is downloaded until you say so. See Settings, Updates.",
        );
      }
    } catch (error) {
      this.lookFailed(error, before, asked);
    }
  }

  private lookFailed(error: unknown, before: UpdateStatus["state"], asked: boolean): void {
    if (error instanceof Offline) {
      // Without a connection it is tried again at the next tick; a known update stays known.
      if (error.answered) this.save({ checkedAt: new Date(this.now()).toISOString() });
      this.state = this.notice ? before : "idle";
      if (asked) this.error = "GitHub did not answer. Check the internet connection and try again later.";
      return;
    }
    this.save({ checkedAt: new Date(this.now()).toISOString() });
    [this.notice, this.proven, this.state] = [null, false, "failed"];
    this.error = error instanceof NoticeRefused ? error.message : "The update notice cannot be read.";
    this.parts.log(`update check: ${this.error} (${error instanceof Error ? error.message : String(error)})`);
  }

  private async download(): Promise<void> {
    const { notice, parts } = this;
    if (!notice || this.isWorking() || this.state === "ready") return;
    if (!this.proven) throw new Error("This app can't check whether the update is genuine. Get it from the release page.");
    const agreed = await parts.ask({
      title: "Download the update?",
      message: `Download theStudio ${notice.version} (${Math.ceil(notice.size / 1e6)} MB)?`,
      detail: "It comes from the project's page on GitHub and is checked before it can be used. Nothing is installed yet.",
      yes: "Download",
    });
    if (!agreed || this.isWorking() || this.notice !== notice) return;
    this.state = "downloading";
    this.progress = 0;
    this.error = null;
    // It takes minutes; the page asks for the state meanwhile.
    void this.fetchInstaller(notice).then(
      () => { this.state = "ready"; parts.log(`installer of ${notice.version} downloaded and checked`); },
      (error: unknown) => {
        this.state = "available";
        this.error = error instanceof NoticeRefused || error instanceof Offline
          ? error.message : "The download did not work. Try again later.";
        parts.log(`update download: ${error instanceof Error ? error.message : String(error)}`);
      },
    ).finally(() => { this.progress = null; });
  }

  private async install(): Promise<void> {
    const { notice, parts } = this;
    if (!notice || !this.proven || this.state !== "ready") return;
    const busy = await parts.isBusy();
    const agreed = await parts.ask({
      title: "Install the update?",
      message: `Close theStudio and install version ${notice.version}?`,
      detail:
        (busy ? "A production may be running. The new version asks before it stops that work.\n\n" : "") +
        "The studio's data is copied first. If the new version does not start, the version you have now comes back.",
      yes: "Install",
    });
    if (!agreed || this.state !== "ready" || this.notice !== notice) return;
    const file = this.fileOf(notice);
    // Again, right before it runs: the file lay on the disk since.
    if (!(await this.isGenuine(file, notice)) || compareVersions(notice.version, parts.version) <= 0) {
      fs.rmSync(file, { force: true });
      this.state = "available";
      this.error = "The downloaded file was changed, so it was deleted. Download it again.";
      parts.log(`update: ${this.error}`);
      return;
    }
    parts.log(`installing ${notice.version}`);
    const problem = await parts.runInstaller(file);
    if (problem) this.error = `The installer did not start: ${problem}`;
  }

  // ── Parts ──────────────────────────────────────────────────────────────

  private isWorking(): boolean {
    return this.state === "checking" || this.state === "downloading";
  }

  private now(): number {
    return this.parts.now?.() ?? Date.now();
  }

  private saved(): Saved {
    const defaults: Saved = { check: true, newest: "", told: "", checkedAt: "" };
    try {
      const saved = JSON.parse(fs.readFileSync(this.settingsFile, "utf-8")) as Partial<Saved>;
      for (const [name, value] of Object.entries(defaults)) {
        if (typeof saved[name as keyof Saved] !== typeof value) delete saved[name as keyof Saved];
      }
      return { ...defaults, ...saved };
    } catch (error) {
      // A file that can't be read may have said "off".
      return (error as NodeJS.ErrnoException).code === "ENOENT" ? defaults : { ...defaults, check: false };
    }
  }

  private save(change: Partial<Saved>): void {
    const partial = `${this.settingsFile}.partial`;
    fs.writeFileSync(partial, JSON.stringify({ ...this.saved(), ...change }), { flush: true });
    fs.renameSync(partial, this.settingsFile);
  }

  private fileOf(notice: UpdateNotice): string {
    return path.join(this.folder, notice.file);
  }

  private async isGenuine(file: string, notice: UpdateNotice): Promise<boolean> {
    try {
      return fs.statSync(file).size === notice.size && (await digest(file)) === notice.sha256;
    } catch {
      return false;
    }
  }

  /** Follows GitHub to its own file servers and nowhere else. */
  private async get(address: string, signal: AbortSignal): Promise<Response> {
    let url = new URL(address);
    for (let hop = 0; hop < MAX_HOPS; hop += 1) {
      let answer: Response;
      try {
        answer = await this.parts.fetch(url.href, {
          // The same for everyone: no cookies, no version, no name of the PC.
          headers: { "User-Agent": "theStudio", Accept: "*/*" },
          redirect: "manual", credentials: "omit", cache: "no-store", referrerPolicy: "no-referrer", signal,
        });
      } catch {
        throw new Offline("GitHub did not answer.");
      }
      if (answer.status < 300 || answer.status >= 400) {
        if (answer.ok) return answer;
        // No release yet, too many requests, or GitHub is out of order.
        throw new Offline(`GitHub answered ${answer.status}.`, true);
      }
      const next = new URL(answer.headers.get("location") ?? "", url);
      if (!isGitHub(next)) throw new NoticeRefused("The update came from a place that is not GitHub, so it is ignored.");
      url = next;
    }
    throw new NoticeRefused("The update could not be found.");
  }

  private async fetchNotice(): Promise<string> {
    const answer = await this.get(FEED_URL, AbortSignal.timeout(ANSWER_MS));
    const blocks: Uint8Array[] = [];
    let size = 0;
    try {
      for await (const block of answer.body as unknown as AsyncIterable<Uint8Array>) {
        size += block.length;
        if (size > MAX_NOTICE_BYTES) throw new NoticeRefused("The update notice is too large, so it is ignored.");
        blocks.push(block);
      }
    } catch (error) {
      if (error instanceof NoticeRefused) throw error;
      throw new Offline("The connection broke off.");
    }
    return Buffer.concat(blocks).toString("utf-8");
  }

  private async fetchInstaller(notice: UpdateNotice): Promise<void> {
    if (this.parts.freeBytes() < notice.size * 3) {
      throw new NoticeRefused("There is not enough free disk space for the update. Make room and try again.");
    }
    // Only this one stays: an older installer here is of no use any more.
    fs.rmSync(this.folder, { recursive: true, force: true });
    fs.mkdirSync(this.folder, { recursive: true });
    const partial = `${this.fileOf(notice)}.partial`;
    const abort = new AbortController();
    let watchdog = setTimeout(() => abort.abort(), STALLED_MS);
    const out = await fs.promises.open(partial, "w");
    const hash = createHash("sha256");
    let size = 0;
    try {
      const answer = await this.get(installerUrl(notice), abort.signal);
      try {
        for await (const block of answer.body as unknown as AsyncIterable<Uint8Array>) {
          clearTimeout(watchdog);
          watchdog = setTimeout(() => abort.abort(), STALLED_MS);
          size += block.length;
          if (size > notice.size) break;
          hash.update(block);
          await out.write(block);
          this.progress = size / notice.size;
        }
      } catch {
        throw new Offline("The download broke off. Try again later.");
      }
      if (size < notice.size) throw new Offline("The download broke off. Try again later.");
      if (size > notice.size || hash.digest("hex") !== notice.sha256) {
        throw new NoticeRefused("The downloaded file is not the one that was released, so it was deleted.");
      }
      await out.sync();
      await out.close();
      fs.renameSync(partial, this.fileOf(notice));
    } finally {
      clearTimeout(watchdog);
      await out.close().catch(() => undefined);
      fs.rmSync(partial, { force: true });
    }
  }
}

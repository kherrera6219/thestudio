// @vitest-environment node
import { execFileSync } from "child_process";
import fs from "fs";
import os from "os";
import path from "path";

import { buildSync } from "esbuild";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ALL_LOGS_BYTES, LineSplitter, RotatingLog, tidyLogs } from "./app-log";

let dir = "";
const plain = (text: string) => text;
const total = () => fs.readdirSync(dir).reduce((sum, name) => sum + fs.statSync(path.join(dir, name)).size, 0);

beforeEach(() => { dir = fs.mkdtempSync(path.join(os.tmpdir(), "logs-")); });
afterEach(() => {
  vi.restoreAllMocks();
  fs.rmSync(dir, { recursive: true, force: true });
});

describe("the app's log", () => {
  const small = (name = "factory") => new RotatingLog({ dir, name, mask: plain, fileBytes: 1000, files: 3 });

  it("moves on to a new file, keeps the newest lines and never grows past its limit", () => {
    let largest = 0;
    for (let i = 0; i < 300; i += 1) {
      // A new object each time: as after a crash or a restart, nothing is remembered.
      small().write(`line ${i}`);
      largest = Math.max(largest, total());
    }
    expect(largest).toBeLessThanOrEqual(3000);
    expect(fs.readdirSync(dir).sort()).toEqual(["factory.1.log", "factory.2.log", "factory.log"]);
    const lines = small().tail(10_000);
    expect(lines.at(-1)).toMatch(/^\d{4}-\S+Z line 299$/);
    expect(lines.map((line) => Number(line.split(" ")[2]))).toEqual(
      Array.from({ length: lines.length }, (_, index) => 300 - lines.length + index),
    );
    expect(small().tail(100).length).toBeLessThan(5);
    expect(small("nothing").tail(100)).toEqual([]);
  });

  it("goes on after a crash in the middle of moving the files", () => {
    fs.writeFileSync(path.join(dir, "factory.2.log"), "oldest\n");
    fs.writeFileSync(path.join(dir, "factory.log"), "x".repeat(990));
    small().write("after the crash");
    expect(fs.readFileSync(path.join(dir, "factory.log"), "utf-8")).toMatch(/after the crash\n$/);
    expect(fs.readFileSync(path.join(dir, "factory.1.log"), "utf-8")).toHaveLength(990);
  });

  it("keeps its limit when another program holds a file, and never throws", () => {
    const log = small();
    fs.writeFileSync(log.file(), "x".repeat(990));
    const rename = vi.spyOn(fs, "renameSync").mockImplementation(() => { throw new Error("EBUSY"); });
    log.write("still here");
    expect(fs.readFileSync(log.file(), "utf-8")).toMatch(/^\S+ still here\n$/);
    rename.mockRestore();
    vi.spyOn(fs, "appendFileSync").mockImplementation(() => { throw new Error("ENOSPC"); });
    expect(log.write("lost")).toContain("lost");
  });

  it("masks before it writes, and cuts an endless line", () => {
    const log = new RotatingLog({ dir, name: "factory", mask: (text) => text.replaceAll("secret", "[hidden]") });
    log.write(`\u001b[1mthe sec\u001b[22mret ${"y".repeat(20_000)}`);
    const written = fs.readFileSync(log.file(), "utf-8");
    expect(written).toContain("the [hidden] y");
    expect(written.length).toBeLessThan(9000);
  });

  it("is on disk when the app dies in the next moment", () => {
    const code = path.join(dir, "log.cjs");
    buildSync({ entryPoints: [path.join(__dirname, "app-log.ts")], outfile: code, bundle: true, platform: "node", format: "cjs" });
    const script = `const { RotatingLog } = require(${JSON.stringify(code)});
      new RotatingLog({ dir: ${JSON.stringify(dir)}, name: "x", mask: (text) => text }).write("last words");
      process.kill(process.pid, "SIGKILL");`;
    expect(() => execFileSync(process.execPath, ["-e", script], { stdio: "ignore" })).toThrow();
    expect(fs.readFileSync(path.join(dir, "x.log"), "utf-8")).toMatch(/last words\n$/);
  });

  it("all logs together stay under 50 MB with the sizes that the app uses", () => {
    for (const name of ["factory", "console-server"]) {
      const log = new RotatingLog({ dir, name, mask: plain });
      const line = "z".repeat(8000);
      for (let i = 0; i < 3500; i += 1) log.write(line);
    }
    expect(total()).toBeGreaterThan(30 * 1024 * 1024);
    expect(total()).toBeLessThan(50 * 1024 * 1024);
    expect(ALL_LOGS_BYTES).toBeLessThan(50 * 1024 * 1024);
  });
});

describe("tidying the logs at the start", () => {
  it("shortens the endless log of an older version, and masks what stays", () => {
    const file = path.join(dir, "factory.log");
    fs.writeFileSync(file, `${"old line with secret\n".repeat(500)}the end\n`);
    fs.writeFileSync(`${file}.partial`, "broken off");
    tidyLogs(dir, (text) => text.replaceAll("secret", "[hidden]"), { fileBytes: 2000, allBytes: 50_000 });
    const left = fs.readFileSync(file, "utf-8");
    expect(left.length).toBeLessThan(2000);
    expect(left).toMatch(/^old line with \[hidden\]\n[\s\S]*the end\n$/);
    expect(left).not.toContain("secret");
    expect(fs.existsSync(`${file}.partial`)).toBe(false);
  });

  it("deletes the oldest logs when all together are too much, and nothing else", () => {
    ["a.log", "b.log", "c.log", "film.mp4"].forEach((name, index) => {
      fs.writeFileSync(path.join(dir, name), "x".repeat(900));
      fs.utimesSync(path.join(dir, name), index + 1, index + 1);
    });
    tidyLogs(dir, plain, { fileBytes: 1000, allBytes: 2000 });
    expect(fs.readdirSync(dir).sort()).toEqual(["b.log", "c.log", "film.mp4"]);
    expect(() => tidyLogs(path.join(dir, "gone"), plain)).not.toThrow();
  });
});

describe("the output of another program", () => {
  it("is cut into whole lines, also when a letter or a key comes in two parts", () => {
    const lines: string[] = [];
    const splitter = new LineSplitter((line) => lines.push(line));
    const bytes = Buffer.from("first\r\nkey=äbc\n\nlast");
    for (const byte of bytes) splitter.push(Buffer.from([byte]));
    expect(lines).toEqual(["first", "key=äbc"]);
    splitter.end();
    expect(lines).toEqual(["first", "key=äbc", "last"]);
    splitter.push(Buffer.alloc(100_000, "w"));
    expect(lines.at(-1)).toHaveLength(100_000);
  });
});

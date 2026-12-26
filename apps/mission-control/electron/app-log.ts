/**
 * The desktop app's own logs, in the Logs folder.
 *
 * Each log is a few files of a fixed size: `factory.log` is the newest, then `factory.1.log`
 * and so on. Every line is masked and written at once, so a crash loses nothing. The size is
 * looked up on disk before each line, so it holds after a crash, a restart and an update too.
 */
import fs from "fs";
import path from "path";
import { StringDecoder } from "string_decoder";

const MB = 1024 * 1024;
/** Everything in the Logs folder together, whoever wrote it. */
export const ALL_LOGS_BYTES = 48 * MB;
const FILE_BYTES = 5 * MB;
/** Two logs of four files of 5 MB: 40 MB. */
const FILES = 4;
const LINE_CHARS = 8 * 1024;
/** Colors for a terminal. They would also hide where a key begins. */
const COLORS = /\u001b\[[0-9;]*m/g;

export type LogOptions = {
  dir: string;
  name: string;
  mask: (text: string) => string;
  fileBytes?: number;
  files?: number;
  now?: () => Date;
};

function sizeOf(file: string): number {
  try {
    return fs.statSync(file).size;
  } catch {
    return 0;
  }
}

export class RotatingLog {
  private readonly fileBytes: number;
  private readonly files: number;

  constructor(private readonly options: LogOptions) {
    this.fileBytes = options.fileBytes ?? FILE_BYTES;
    this.files = options.files ?? FILES;
  }

  file(age = 0): string {
    return path.join(this.options.dir, `${this.options.name}${age ? `.${age}` : ""}.log`);
  }

  /** Writes one line. It never throws: logging must not break the app. */
  write(colored: string): string {
    const line = colored.replace(COLORS, "");
    const short = line.length > LINE_CHARS ? `${line.slice(0, LINE_CHARS)}... (cut)` : line;
    const stamped = `${(this.options.now?.() ?? new Date()).toISOString()} ${this.options.mask(short)}`;
    try {
      fs.mkdirSync(this.options.dir, { recursive: true });
      const text = `${stamped}\n`;
      if (sizeOf(this.file()) + Buffer.byteLength(text) > this.fileBytes) this.rotate();
      fs.appendFileSync(this.file(), text, "utf-8");
    } catch {
      // A full disk, or a file that another program holds: the line is lost, the app goes on.
    }
    return stamped;
  }

  private rotate(): void {
    try {
      for (let age = this.files - 1; age > 0; age -= 1) {
        if (fs.existsSync(this.file(age - 1))) fs.renameSync(this.file(age - 1), this.file(age));
      }
    } catch {
      // Another program has a file open. Start this one again rather than grow past the limit.
      fs.truncateSync(this.file());
    }
  }

  /** The newest lines, oldest first. */
  tail(bytes: number): string[] {
    const parts: string[] = [];
    let left = bytes;
    for (let age = 0; age < this.files && left > 0; age += 1) {
      const text = readEnd(this.file(age), left);
      left -= Buffer.byteLength(text);
      parts.unshift(text);
    }
    return parts.join("").split("\n").filter(Boolean);
  }
}

/** The last whole lines of a file, up to a number of bytes. */
function readEnd(file: string, bytes: number): string {
  const size = sizeOf(file);
  if (size === 0) return "";
  const start = Math.max(0, size - bytes);
  const buffer = Buffer.alloc(size - start);
  const handle = fs.openSync(file, "r");
  try {
    fs.readSync(handle, buffer, 0, buffer.length, start);
  } finally {
    fs.closeSync(handle);
  }
  const text = buffer.toString("utf-8");
  return start === 0 ? text : text.slice(text.indexOf("\n") + 1);
}

/**
 * Brings the Logs folder under its limit at the start. Older versions let factory.log grow
 * without end; of such a file the end is kept.
 */
export function tidyLogs(
  dir: string,
  mask: (text: string) => string,
  { fileBytes = FILE_BYTES, allBytes = ALL_LOGS_BYTES } = {},
): void {
  try {
    if (!fs.existsSync(dir)) return;
    const logs = fs
      .readdirSync(dir, { withFileTypes: true })
      .filter((entry) => entry.isFile() && /\.log(\.partial)?$/.test(entry.name))
      .map((entry) => path.join(dir, entry.name));
    for (const file of logs) {
      if (file.endsWith(".partial")) fs.rmSync(file, { force: true });
      else if (sizeOf(file) > fileBytes) {
        // Masking can make a line longer, so half the size is kept.
        fs.writeFileSync(`${file}.partial`, mask(readEnd(file, fileBytes / 2)));
        fs.renameSync(`${file}.partial`, file);
      }
    }
    const newestFirst = logs
      .filter((file) => fs.existsSync(file))
      .map((file) => ({ file, at: fs.statSync(file).mtimeMs, size: sizeOf(file) }))
      .sort((a, b) => b.at - a.at);
    let total = 0;
    for (const { file, size } of newestFirst) {
      total += size;
      if (total > allBytes) fs.rmSync(file, { force: true });
    }
  } catch {
    // Tried again at the next start.
  }
}

/** Makes whole lines of a program's output, so that no key is written in two unmasked halves. */
export class LineSplitter {
  private readonly decoder = new StringDecoder("utf-8");
  private rest = "";

  constructor(private readonly onLine: (line: string) => void) {}

  push(chunk: Buffer): void {
    const lines = (this.rest + this.decoder.write(chunk)).split(/\r?\n/);
    this.rest = lines.pop() ?? "";
    // Something without line ends must not fill the memory.
    if (this.rest.length > 8 * LINE_CHARS) lines.push(...this.takeRest());
    for (const line of lines) if (line.trim()) this.onLine(line);
  }

  end(): void {
    for (const line of this.takeRest()) if (line.trim()) this.onLine(line);
  }

  private takeRest(): string[] {
    const { rest } = this;
    this.rest = "";
    return [rest];
  }
}

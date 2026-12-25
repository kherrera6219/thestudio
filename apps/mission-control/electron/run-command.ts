/** Runs a command line tool and collects its output, with a limit on how long it may take. */
import { spawn } from "child_process";

export type RunResult = {
  /** The exit code; null when the program could not start or was stopped. */
  code: number | null;
  output: string;
  /** The program is not installed (or not on PATH). */
  missing: boolean;
  timedOut: boolean;
};

export type RunOptions = {
  onLine?: (line: string) => void;
  /** Stop the program after this long. Leave out only for work that may take hours. */
  timeoutMs?: number;
  env?: Record<string, string>;
};

export function runCommand(command: string, args: string[], options: RunOptions = {}): Promise<RunResult> {
  return new Promise((resolve) => {
    const child = spawn(command, args, {
      stdio: ["ignore", "pipe", "pipe"],
      windowsHide: true,
      env: { ...process.env, ...options.env },
    });
    let output = "";
    let timer: NodeJS.Timeout | undefined;
    const finish = (result: Omit<RunResult, "output">) => {
      clearTimeout(timer);
      resolve({ ...result, output });
    };
    const consume = (chunk: Buffer) => {
      const text = chunk.toString();
      output += text;
      for (const line of text.split(/[\r\n]+/)) {
        if (line.trim()) options.onLine?.(line.trim());
      }
    };
    child.stdout?.on("data", consume);
    child.stderr?.on("data", consume);
    child.on("error", (error: NodeJS.ErrnoException) => {
      output += String(error);
      finish({ code: null, missing: error.code === "ENOENT", timedOut: false });
    });
    child.on("exit", (code) => finish({ code, missing: false, timedOut: false }));
    if (options.timeoutMs) {
      timer = setTimeout(() => {
        output += `stopped: no answer within ${Math.round((options.timeoutMs ?? 0) / 1000)} s`;
        child.kill();
        // Don't wait for the exit: a stuck program may not end when it is told to.
        finish({ code: null, missing: false, timedOut: true });
      }, options.timeoutMs);
    }
  });
}

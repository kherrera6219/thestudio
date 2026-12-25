import { describe, expect, it } from "vitest";
import { runCommand } from "./run-command";

const node = (script: string) => ["-e", script];

describe("runCommand", () => {
  it("returns the exit code, the output and each line", async () => {
    const lines: string[] = [];
    const result = await runCommand(
      process.execPath,
      node('console.log("one\\n\\ntwo " + process.env.EXTRA); process.exit(3)'),
      { onLine: (line) => lines.push(line), env: { EXTRA: "value" }, timeoutMs: 20_000 },
    );
    expect(result).toMatchObject({ code: 3, missing: false, timedOut: false });
    expect(lines).toEqual(["one", "two value"]);
  });

  it("gives up on a program that never answers", async () => {
    const result = await runCommand(process.execPath, node("setInterval(() => {}, 1000)"), { timeoutMs: 300 });
    expect(result).toMatchObject({ code: null, missing: false, timedOut: true });
  });

  it("says when the program is not installed", async () => {
    expect(await runCommand("no-such-program-here", [])).toMatchObject({ code: null, missing: true });
  });
});

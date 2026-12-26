/** The app as the tests of main.ts open it. */
import { expect, vi } from "vitest";

import { launch, SAME_BUILD, type Options } from "./shell";

export const DEV = "http://localhost:3200";
export const running = () => SAME_BUILD;

/** The app as a developer runs it: a tray, and a studio that is already up. */
export async function open(options: Options = {}) {
  const shell = await launch({ env: { ELECTRON_DEV: "1" }, gateway: running, ...options });
  await vi.waitFor(() => expect(shell.consoleWindow()?.url).toBe(DEV));
  shell.consoleWindow()!.emit("ready-to-show");
  return shell;
}

/** The installed app on a PC where it ran before, with the studio stopped. */
export const installed = (options: Options = {}) =>
  launch({ packaged: true, configured: "ANTHROPIC_API_KEY=\n", ...options });

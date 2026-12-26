/** What the person reads about an update (upgrade.ts). */
import type { Build } from "./stack-version";
import type { Outcome } from "./upgrade-steps";

type Words = { title: string; message: string; detail: string };

/** What to tell the person; null when all is well. */
export function outcomeWords(outcome: Outcome, build: Build): Words | null {
  switch (outcome.result) {
    case "started":
      return null;
    case "kept_old":
      return {
        title: "The studio was not updated",
        message: `The update to version ${build.version} did not begin. The studio runs on version ${outcome.from.version} as before.`,
        detail: `${outcome.reason}\n\nNothing was changed. The app tries again at its next start.`,
      };
    case "went_back":
      if (outcome.before) return null; // said then, and asked at the start (main.ts)
      return {
        title: "The update did not work",
        message: `Version ${build.version} did not start, so the studio runs on version ${outcome.from.version} again.`,
        detail: [
          `${outcome.reason} Your films, spending and activity log are as they were.`,
          ...outcome.notes,
          `This window is still the new app, so some things may not work until you put the ${outcome.from.version} app back or the update works.`,
        ].join("\n\n"),
      };
    case "failed":
      if (outcome.kept.length === 0) return null;
      return {
        title: "The update stopped half way",
        message: "Neither the new nor the older version of the studio starts. Nothing was deleted.",
        detail: [
          outcome.reason,
          `What is kept:\n${outcome.kept.map((line) => `- ${line}`).join("\n")}`,
          "What to do: restart the PC, start Docker Desktop, then start this app again; it goes on where it stopped. " +
            `If that does not help, install version ${outcome.from?.version ?? "before this one"} again. ` +
            "Don't uninstall with \"Remove my data\", and don't reset Docker Desktop: your films are in there.",
        ].join("\n\n"),
      };
  }
}

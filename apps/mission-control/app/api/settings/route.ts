import { consoleProblems } from "../../lib/server/config";
import { traced } from "../../lib/server/log";
import { requireOperatorRequestSession } from "../../lib/server/operator-session";

/** The console's own settings that are not used as they were written, for Settings. */
export const GET = traced(
  (request) => requireOperatorRequestSession(request) ?? Response.json({ problems: consoleProblems() }),
);

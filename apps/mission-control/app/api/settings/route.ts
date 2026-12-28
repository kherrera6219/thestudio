import { consoleProblems } from "../../lib/server/config";
import { requireOperatorRequestSession } from "../../lib/server/operator-session";

/** The console's own settings that are not used as they were written, for Settings. */
export async function GET(request: Request): Promise<Response> {
  return requireOperatorRequestSession(request) ?? Response.json({ problems: consoleProblems() });
}

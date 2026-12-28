import "server-only";

import { AsyncLocalStorage } from "node:async_hooks";

import { cleanReference, newReference, REFERENCE_HEADER } from "../reference";

const current = new AsyncLocalStorage<string>();

/** The reference number of the request that is being answered, or an empty text. */
export const currentReference = (): string => current.getStore() ?? "";

type Fields = Record<string, string | number | undefined>;

/**
 * One line in the shape of the other services' logs (shared_runtime/logging_config.py). Pass
 * only what anyone with the logs may read: never a body, a key or the text of an error.
 */
export function logLine(level: "INFO" | "WARNING" | "ERROR", event: string, fields: Fields = {}): void {
  const line = JSON.stringify({
    ts: new Date().toISOString(),
    level,
    logger: "console",
    service: "mission-control",
    request_id: currentReference(),
    event,
    ...fields,
  });
  if (level === "ERROR") console.error(line);
  else console.log(line);
}

/** What went wrong, without its text: that can hold an address or a key. */
export function kindOf(error: unknown): string {
  if (!(error instanceof Error)) return typeof error;
  const code = (error.cause as { code?: unknown } | undefined)?.code;
  return typeof code === "string" ? `${error.name} ${code}` : error.name;
}

type Handler<Rest extends unknown[]> = (request: Request, ...rest: Rest) => Response | Promise<Response>;

/**
 * Answers with the request's reference number, its own or a new one, and writes a line for
 * each request that changes something or fails. Reading is left out: pages do it all the time.
 */
export function traced<Rest extends unknown[]>(handler: Handler<Rest>): (request: Request, ...rest: Rest) => Promise<Response> {
  return (request, ...rest) => {
    const reference = cleanReference(request.headers.get(REFERENCE_HEADER)) || newReference();
    return current.run(reference, async () => {
      const started = performance.now();
      const say = (status: number) => {
        if (status < 400 && request.method === "GET") return;
        logLine(status >= 500 ? "ERROR" : status >= 400 ? "WARNING" : "INFO", "request", {
          method: request.method,
          path: new URL(request.url).pathname,
          status,
          duration_ms: Math.round(performance.now() - started),
        });
      };
      try {
        const response = await handler(request, ...rest);
        response.headers.set("X-Correlation-Id", reference);
        say(response.status);
        return response;
      } catch (error) {
        logLine("ERROR", "crashed", { error: kindOf(error) });
        say(500);
        return Response.json(
          { detail: "The console could not do that. Try again.", request_id: reference },
          { status: 500, headers: { "X-Correlation-Id": reference } },
        );
      }
    });
  };
}

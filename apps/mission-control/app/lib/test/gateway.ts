/**
 * A stand-in for the console's own server, so a page is tested with its real API client.
 *
 * Name each route as "METHOD /path": gateway paths without the /api/gateway prefix, the
 * console's own routes with /api. An answer is the JSON body, or a function that makes it
 * (it may wait, or throw `refuse(...)`). Anything not named answers 404.
 */
import { vi } from "vitest";

type Request = { body: unknown; query: URLSearchParams };
// eslint-disable-next-line @typescript-eslint/no-explicit-any -- each answer types its own body
type Answer = object | null | ((request: { body: any; query: URLSearchParams }) => unknown);

class Refusal {
  constructor(
    readonly status: number,
    readonly detail: unknown,
  ) {}
}

/** An error answer from the server. */
export function refuse(status: number, detail: unknown): Refusal {
  return new Refusal(status, detail);
}

/** The server cannot be reached at all. */
export function unreachable(): never {
  throw new TypeError("Failed to fetch");
}

/** An answer the test gives later, to look at the page while it waits. */
export function later<T>() {
  let answer!: (value: T) => void;
  const promise = new Promise<T>((resolve) => {
    answer = resolve;
  });
  return { promise, answer };
}

export function serve(routes: Record<string, Answer>) {
  const table = new Map<string, Answer>(Object.entries(routes));
  const requests: Array<Request & { route: string }> = [];

  vi.stubGlobal("fetch", async (input: string, init: RequestInit = {}) => {
    const url = new URL(input, "http://localhost:3200");
    const route = `${init.method ?? "GET"} ${url.pathname.replace(/^\/api\/gateway/, "")}`;
    const request = {
      body: typeof init.body === "string" ? JSON.parse(init.body) : undefined,
      query: url.searchParams,
    };
    requests.push({ route, ...request });
    const known = table.get(route) ?? refuse(404, `No answer for ${route}`);
    let answer: unknown;
    try {
      answer = await (typeof known === "function" ? known(request) : known);
    } catch (thrown) {
      if (!(thrown instanceof Refusal)) throw thrown;
      answer = thrown;
    }
    return answer instanceof Refusal
      ? Response.json({ detail: answer.detail }, { status: answer.status })
      : Response.json(answer ?? null);
  });

  return {
    /** Change one answer from here on. */
    set: (route: string, answer: Answer) => void table.set(route, answer),
    /** The bodies sent to one route, oldest first. */
    sent: (route: string) => requests.filter((request) => request.route === route).map(({ body }) => body),
  };
}

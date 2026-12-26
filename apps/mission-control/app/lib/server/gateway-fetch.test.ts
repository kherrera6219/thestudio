// @vitest-environment node
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";

import { Agent } from "undici";
import { afterEach, describe, expect, it } from "vitest";

import { GATEWAY_WAIT_MS, gatewayFetch, gaveUpWaiting } from "./gateway-fetch";
import { traced } from "./log";

let server: Server | undefined;

async function serve(delayMs: number): Promise<string> {
  server = createServer((request, response) => {
    let body = "";
    request.on("data", (chunk: Buffer) => (body += chunk.toString()));
    request.on("end", () => {
      setTimeout(() => {
        response.writeHead(201, { "x-seen": String(request.headers["x-api-key"]), "x-reference": String(request.headers["x-request-id"]) });
        response.end(`${request.method} ${body}`);
      }, delayMs);
    });
  });
  await new Promise<void>((resolve) => server?.listen(0, "127.0.0.1", resolve));
  return `http://127.0.0.1:${(server.address() as AddressInfo).port}/`;
}

afterEach(() => {
  server?.closeAllConnections();
  server?.close();
});

describe("gatewayFetch", () => {
  it("waits longer than the gateway's own 10 minutes", () => {
    expect(GATEWAY_WAIT_MS).toBeGreaterThan(600_000);
  });

  it("sends the request and returns the answer", async () => {
    const response = await gatewayFetch(await serve(0), {
      method: "POST",
      headers: new Headers({ "x-api-key": "k" }),
      body: new TextEncoder().encode("{}").buffer as ArrayBuffer,
    });

    expect(response.status).toBe(201);
    expect(new Headers(response.headers).get("x-seen")).toBe("k");
    // The route hands the body on as a stream.
    expect(await new Response(response.body).text()).toBe("POST {}");
  });

  it("carries the reference number of the request it is made for", async () => {
    const url = await serve(0);
    const ask = async () => new Response(null, await gatewayFetch(url, { method: "GET", headers: new Headers() }));
    const answer = await traced(ask)(new Request("http://localhost/", { headers: { "X-Request-Id": "k7f3-92qd-4m8x" } }));
    expect(answer.headers.get("x-reference")).toBe("k7f3-92qd-4m8x");
    expect((await ask()).headers.get("x-reference")).toBe("undefined");
  });

  it("tells a slow answer from a gateway that is not there", async () => {
    const headers = new Headers();
    const url = await serve(3_000);
    const impatient = new Agent({ headersTimeout: 200 });
    const slow = await gatewayFetch(url, { method: "GET", headers }, impatient).catch((error: unknown) => error);
    expect(gaveUpWaiting(slow)).toBe(true);

    const gone = await gatewayFetch("http://127.0.0.1:1/", { method: "GET", headers }).catch((error: unknown) => error);
    expect(gone).toBeInstanceOf(Error);
    expect(gaveUpWaiting(gone)).toBe(false);
  });
});

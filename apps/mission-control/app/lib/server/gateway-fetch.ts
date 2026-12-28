import { Agent, fetch as undiciFetch, type RequestInit as UndiciRequestInit } from "undici";

import { REFERENCE_HEADER } from "../reference";
import { currentReference } from "./log";

/**
 * How long to wait for the gateway to start answering. Writing a long script is one
 * held request, and the gateway itself waits 10 minutes for it. Node's own fetch gives
 * up after 5, while the studio keeps working and spending.
 */
export const GATEWAY_WAIT_MS = 11 * 60_000;

export type GatewayInit = {
  method: string;
  headers: Headers;
  body?: ArrayBuffer;
  signal?: AbortSignal;
};

let agent: Agent | undefined;

/** Fetch with the long wait. Node's fetch can't take the setting, so undici's own is used. */
export async function gatewayFetch(url: string, init: GatewayInit, dispatcher?: Agent): Promise<Response> {
  agent ??= new Agent({ headersTimeout: GATEWAY_WAIT_MS, bodyTimeout: GATEWAY_WAIT_MS });
  const headers = new Headers(init.headers);
  if (!headers.has(REFERENCE_HEADER) && currentReference()) headers.set(REFERENCE_HEADER, currentReference());
  const options: UndiciRequestInit = {
    method: init.method,
    headers: [...headers],
    body: init.body,
    signal: init.signal,
    dispatcher: dispatcher ?? agent,
  };
  return (await undiciFetch(url, options)) as unknown as Response;
}

/** Whether a request failed because the answer did not come in time. */
export function gaveUpWaiting(error: unknown): boolean {
  const cause = error instanceof Error ? (error.cause as { code?: unknown } | undefined) : undefined;
  return cause?.code === "UND_ERR_HEADERS_TIMEOUT";
}

/**
 * One key for each thing a person asks for, sent as `Idempotency-Key`.
 *
 * The studio does what a key asks for once, and gives the same answer again when the key
 * comes back. So while nobody knows how a request ended (the connection broke, or no answer
 * came), pressing the same button again sends the same key, and nothing is made or paid
 * twice. Once the answer is known, the next press is a new action with a new key.
 */

const KEPT_MS = 15 * 60_000;

const open = new Map<string, { key: string; at: number }>();

function newKey(): string {
  // randomUUID needs a secure page, which the console is not on a plain local address.
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** The key for this action: the one from before when its end is not known yet. */
export function keyFor(action: string): string {
  const before = open.get(action);
  const key = before && Date.now() - before.at < KEPT_MS ? before.key : newKey();
  open.set(action, { key, at: Date.now() });
  return key;
}

/** The studio still works on the first request with this key. */
export function stillRunning(response: Response): boolean {
  return response.status === 409 && response.headers.has("Retry-After");
}

/** Forget the key when this answer says how the action ended. */
export function settle(action: string, key: string, response: Response): void {
  const known =
    response.headers.has("Idempotency-Replayed") ||
    (response.status < 500 && response.status !== 408 && !stillRunning(response));
  if (known && open.get(action)?.key === key) {
    open.delete(action);
  }
}

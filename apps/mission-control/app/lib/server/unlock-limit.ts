/**
 * Slows down guessing of the console's admin key. After a few wrong keys in a row the
 * console waits before it looks at another one, twice as long each time.
 *
 * The count is for the console as a whole: it has one key, and the caller's address can be
 * faked behind a proxy. It is in memory, so a restart clears it.
 */
const FREE_ATTEMPTS = 5;
const FIRST_WAIT_MS = 30_000;
const LONGEST_WAIT_MS = 15 * 60_000;

let wrongInARow = 0;
let blockedUntil = 0;

/** Seconds until the next key is looked at; 0 when it may be tried now. */
export function unlockWaitSeconds(now = Date.now()): number {
  return Math.max(0, Math.ceil((blockedUntil - now) / 1000));
}

export function recordWrongKey(now = Date.now()): void {
  wrongInARow += 1;
  if (wrongInARow >= FREE_ATTEMPTS) {
    const wait = Math.min(LONGEST_WAIT_MS, FIRST_WAIT_MS * 2 ** (wrongInARow - FREE_ATTEMPTS));
    blockedUntil = now + wait;
  }
}

export function clearWrongKeys(): void {
  wrongInARow = 0;
  blockedUntil = 0;
}

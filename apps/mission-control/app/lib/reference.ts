/**
 * The reference number of one action, such as `k7f3-92qd-4m8x`. The console makes it, every
 * service writes it in its log lines, and an error shows it. The same rules as in
 * shared_runtime/audit_identity.py.
 */
const READABLE = "23456789abcdefghjkmnpqrstvwxyz"; // nothing that reads like something else

export const REFERENCE_HEADER = "X-Request-Id";

export function newReference(): string {
  const drawn: string[] = [];
  while (drawn.length < 12) {
    const [byte] = crypto.getRandomValues(new Uint8Array(1));
    // 240 is the largest multiple of 30 in a byte, so that every sign is as likely.
    if (byte < 240) drawn.push(READABLE[byte % READABLE.length]);
  }
  return [0, 4, 8].map((start) => drawn.slice(start, start + 4).join("")).join("-");
}

/** A caller's own number when it is a plain token, else an empty text. */
export function cleanReference(value: string | null | undefined): string {
  const candidate = (value ?? "").trim();
  return /^[A-Za-z0-9._:-]{1,128}$/.test(candidate) ? candidate : "";
}

const SHOWN = / Reference: \S+$/;

/** A message with the number that finds it in the logs. */
export function withReference(message: string, reference: string | null | undefined): string {
  if (!reference || !message || SHOWN.test(message)) return message;
  return `${/[.!?…]$/.test(message) ? message : `${message}.`} Reference: ${reference}`;
}

/** The message and its reference apart, for code that looks at the words. */
export function splitReference(message: string): [words: string, reference: string] {
  const found = SHOWN.exec(message);
  return found ? [message.slice(0, found.index), found[0].trim().slice("Reference: ".length)] : [message, ""];
}

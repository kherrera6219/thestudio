/**
 * Which addresses the desktop app may show, and which go to the PC's own browser.
 *
 * Addresses are compared after parsing: `http://localhost.evil.example` and
 * `http://localhost@evil.example` start like the console's address but are not it.
 */

function parsed(url: string): URL | null {
  try {
    return new URL(url);
  } catch {
    return null;
  }
}

/** Whether a page belongs to the console: same protocol, host and port. */
export function isConsolePage(url: string, consoleUrl: string): boolean {
  const page = parsed(url);
  const home = parsed(consoleUrl);
  return page !== null && home !== null && page.origin === home.origin && page.origin !== "null";
}

/** Whether a link may be handed to the browser. Other schemes can start programs. */
export function isWebLink(url: string): boolean {
  const protocol = parsed(url)?.protocol;
  return protocol === "https:" || protocol === "http:";
}

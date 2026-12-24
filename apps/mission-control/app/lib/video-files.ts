/**
 * Names for videos saved from the console. Shared by the pages and the desktop
 * app's main process, so it must not import anything from either.
 */

const RESERVED_ON_WINDOWS = /^(con|prn|aux|nul|com\d|lpt\d)$/i;
const MAX_NAME = 120;

/** A name Windows, macOS and Linux all accept, without an extension. */
export function safeFileName(name: string): string {
  const cleaned = Array.from(name, (ch) => (ch < " " || '<>:"/\\|?*'.includes(ch) ? " " : ch))
    .join("")
    .replace(/\s+/g, " ")
    .slice(0, MAX_NAME)
    .replace(/^[. ]+|[. ]+$/g, "");
  if (!cleaned) {
    return "video";
  }
  // Windows reserves these names whatever follows the first dot.
  return RESERVED_ON_WINDOWS.test(cleaned.split(".")[0].trim()) ? `_${cleaned}` : cleaned;
}

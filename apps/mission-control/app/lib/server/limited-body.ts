const DEFAULT_MAX_REQUEST_BYTES = 2 * 1024 * 1024;

/** What a request to the console may hold: the backend's own setting and default. */
export function maxRequestBytes(): number {
  const set = Number(process.env.STUDIO_MAX_REQUEST_BYTES);
  return Number.isInteger(set) && set > 0 ? set : DEFAULT_MAX_REQUEST_BYTES;
}

function shownSize(size: number): string {
  for (const [unit, factor] of [["MB", 1024 ** 2], ["KB", 1024]] as const) {
    if (size >= factor) return `${(size / factor).toFixed(1).replace(/\.0$/, "")} ${unit}`;
  }
  return `${size} bytes`;
}

/**
 * The request's body, or a 413 answer once it is over the limit. A declared length is
 * refused before anything is read; without one the bytes are counted as they arrive.
 */
export async function readLimitedBody(request: Request, limit = maxRequestBytes()): Promise<ArrayBuffer | Response> {
  const tooLarge = () =>
    Response.json(
      { detail: `This request is too large. The most accepted here is ${shownSize(limit)}.` },
      { status: 413 },
    );
  if (Number(request.headers.get("content-length") ?? 0) > limit) return tooLarge();
  if (!request.body) return new ArrayBuffer(0);

  const reader = request.body.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > limit) {
      await reader.cancel();
      return tooLarge();
    }
    chunks.push(value);
  }
  const body = new Uint8Array(size);
  let at = 0;
  for (const chunk of chunks) {
    body.set(chunk, at);
    at += chunk.byteLength;
  }
  return body.buffer;
}

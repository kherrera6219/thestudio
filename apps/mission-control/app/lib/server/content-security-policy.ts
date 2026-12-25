/**
 * The page's Content-Security-Policy. Scripts run only from this server's own files or with
 * the nonce made for this one page load, so text that gets into a page cannot run as code.
 */
export function contentSecurityPolicy(nonce: string, development: boolean): string {
  const local = "http://localhost:* http://127.0.0.1:* ws://localhost:* ws://127.0.0.1:*";
  return [
    `default-src 'self' ${local}`,
    // React's development build uses eval for its error overlay.
    `script-src 'self' 'nonce-${nonce}'${development ? " 'unsafe-eval'" : ""}`,
    // React writes style attributes, which a nonce cannot cover.
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    `connect-src 'self' ${local}`,
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}

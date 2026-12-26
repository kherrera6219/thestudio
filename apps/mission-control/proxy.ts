import { randomBytes } from "node:crypto";

import { NextResponse, type NextRequest } from "next/server";

import { text } from "./app/lib/server/config";
import { contentSecurityPolicy } from "./app/lib/server/content-security-policy";
import { getDesktopAuthToken, isOperatorSessionBypassed } from "./app/lib/server/operator-session";
import { evaluateRequest, parseAllowedHosts } from "./app/lib/server/request-origin-guard";

/**
 * Refuses DNS-rebinding and cross-site requests before any route runs; see
 * app/lib/server/request-origin-guard.ts. MISSION_CONTROL_ALLOWED_HOSTS
 * (comma-separated hostnames) admits non-loopback names, e.g. a LAN or
 * reverse-proxy hostname.
 *
 * Every page also gets a Content-Security-Policy with a nonce of its own.
 */
export function proxy(request: NextRequest) {
  const decision = evaluateRequest(
    {
      method: request.method,
      pathname: request.nextUrl.pathname,
      headers: request.headers,
    },
    {
      bypassActive: isOperatorSessionBypassed() || getDesktopAuthToken().length > 0,
      allowedHosts: parseAllowedHosts(text("MISSION_CONTROL_ALLOWED_HOSTS")),
    },
  );
  if (!decision.ok) {
    return NextResponse.json({ detail: decision.reason }, { status: decision.status });
  }
  const nonce = randomBytes(16).toString("base64");
  const policy = contentSecurityPolicy(nonce, process.env.NODE_ENV === "development");
  // Next.js reads the policy from the request to put the nonce on its own scripts.
  const headers = new Headers(request.headers);
  headers.set("x-nonce", nonce);
  headers.set("Content-Security-Policy", policy);
  const response = NextResponse.next({ request: { headers } });
  response.headers.set("Content-Security-Policy", policy);
  return response;
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};

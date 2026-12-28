import { NextResponse } from "next/server";

import { traced } from "../../../lib/server/log";
import { clearOperatorSessionCookie } from "../../../lib/server/operator-session";

export const runtime = "nodejs";

export const POST = traced(() => {
  const response = NextResponse.json({ logged_out: true });
  clearOperatorSessionCookie(response);
  return response;
});

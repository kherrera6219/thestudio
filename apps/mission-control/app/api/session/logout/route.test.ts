// @vitest-environment node
import { expect, it } from "vitest";

import { OPERATOR_SESSION_COOKIE_NAME } from "../../../lib/server/operator-session";
import { POST } from "./route";

it("makes the browser forget the session", async () => {
  const response = await POST(new Request("http://localhost/api/session/logout", { method: "POST" }));
  expect(await response.json()).toEqual({ logged_out: true });
  const cookie = response.headers.get("set-cookie");
  expect(cookie).toContain(`${OPERATOR_SESSION_COOKIE_NAME}=;`);
  expect(cookie).toContain("Max-Age=0");
});

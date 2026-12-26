// @vitest-environment node
import { describe, expect, it } from "vitest";

import { Masker, secretValues } from "./redact";

// Put together here, so that no scanner takes them for real ones.
const key = (start: string) => start + "Zq7".repeat(9);

describe("masking a log line", () => {
  const masker = new Masker();

  it.each([
    ["a key of a provider", `using ${key("sk-ant-")} now`, "using [hidden] now"],
    ["a key of Google", `${key("AI" + "za")}x`, "[hidden]"],
    ["a token of GitHub", `clone ${key("gh" + "p_")}`, "clone [hidden]"],
    ["a sign-in header", "Authorization: Bearer abcdefgh.ijkl", /^(?!.*abcdefgh)/],
    ["a password in an address", "redis://user:hunter22@redis:6380/0", "redis://user:[hidden]@redis:6380/0"],
    ["a password setting", "POSTGRES_PASSWORD=hunter22 next", "POSTGRES_PASSWORD=[hidden] next"],
    ["JSON", '{"api_key": "hunter 22", "n": 1}', '{"api_key": [hidden], "n": 1}'],
    ["JSON inside JSON", String.raw`{\"password\": \"hunter 22\"}`, /^(?!.*hunter)/],
    ["a flag", "redis-server --requirepass hunter22 --port 1", "redis-server --requirepass [hidden] --port 1"],
    ["a long run", `x ${"0a1b".repeat(16)} y`, "x [hidden] y"],
    ["an email address", "from jo.doe+x@mail.example.com!", "from [email]!"],
    ["a Windows folder", String.raw`C:\Users\Jo Doe\AppData\x.log`, String.raw`C:\Users\[user]\AppData\x.log`],
    ["a Windows folder in JSON", String.raw`"C:\\Users\\Jo\\x"`, String.raw`"C:\\Users\\[user]\\x"`],
    ["a Linux folder", "open /home/jo/x failed", "open /home/[user]/x failed"],
    ["a private key", "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----", "[hidden]"],
  ])("hides %s", (_what, line, expected) => {
    if (expected instanceof RegExp) expect(masker.mask(line)).toMatch(expected);
    else expect(masker.mask(line)).toBe(expected);
  });

  it.each([
    `Digest: sha256:${"0a1b".repeat(16)}`,
    "request 6f1f7a52-6d0e-4b0e-9d54-1f0e8f9f1a11 took 3 s",
    "setting STUDIO_38_AUDIENCE_SERVICE_API_KEY is missing",
    "new random passwords for: POSTGRES_PASSWORD, REDIS_PASSWORD",
    "keys in backend.env: protected",
  ])("leaves what helps: %s", (line) => expect(masker.mask(line)).toBe(line));

  it("hides this studio's own passwords, whatever they look like", () => {
    const own = new Masker();
    own.learn(secretValues({
      POSTGRES_PASSWORD: "blue horse staple", REDIS_URL: "redis://:green-door-9@redis:6380/0",
      ORCHESTRATOR_API_KEYS: "operator-key-0123456:admin,observe", LLM_PROVIDER: "gemini-provider", MCP_API_KEY: "short",
      GEMINI_API_KEY: "changeme", VAULT_ADMIN_KEY: undefined,
    }));
    const text = "blue horse staple / green-door-9 / operator-key-0123456 / gemini-provider / short / changeme";
    expect(own.mask(text)).toBe("[hidden] / [hidden] / [hidden] / gemini-provider / short / changeme");
    expect(own.holdsKnown("a green-door-9 b")).toBe(true);
    expect(own.holdsKnown("nothing")).toBe(false);
  });
});

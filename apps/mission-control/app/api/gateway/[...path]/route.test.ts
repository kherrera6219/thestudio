import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { deleteVaultSlot, upsertVaultSlot } from "../../../lib/server/vault";
import { GET, POST } from "./route";

const fetchMock = vi.fn<typeof fetch>();

// The route's own long-waiting fetch; gateway-fetch.test.ts covers it.
vi.mock("../../../lib/server/gateway-fetch", async (original) => ({
  ...(await original<typeof import("../../../lib/server/gateway-fetch")>()),
  gatewayFetch: (url: string, init: RequestInit) => fetchMock(url, init),
}));
const ORIGINAL_BYPASS = process.env.MISSION_CONTROL_BYPASS_AUTH;
const ORIGINAL_SESSION_SECRET = process.env.MISSION_CONTROL_SESSION_SECRET;
const ORIGINAL_ADMIN_KEY = process.env.MISSION_CONTROL_ADMIN_KEY;

function context(path: string[]) {
  return { params: Promise.resolve({ path }) };
}

describe("gateway proxy route", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
    process.env.MISSION_CONTROL_BYPASS_AUTH = "true";
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    if (ORIGINAL_BYPASS === undefined) {
      delete process.env.MISSION_CONTROL_BYPASS_AUTH;
    } else {
      process.env.MISSION_CONTROL_BYPASS_AUTH = ORIGINAL_BYPASS;
    }
    if (ORIGINAL_SESSION_SECRET === undefined) {
      delete process.env.MISSION_CONTROL_SESSION_SECRET;
    } else {
      process.env.MISSION_CONTROL_SESSION_SECRET = ORIGINAL_SESSION_SECRET;
    }
    if (ORIGINAL_ADMIN_KEY === undefined) {
      delete process.env.MISSION_CONTROL_ADMIN_KEY;
    } else {
      process.env.MISSION_CONTROL_ADMIN_KEY = ORIGINAL_ADMIN_KEY;
    }
  });

  it("rejects requests without an operator session, before contacting the backend", async () => {
    // Regression: this catch-all proxy handles nearly all backend traffic
    // (mission creation, /internal/* routes) and previously had no operator
    // session gate at all, unlike every sibling privileged route.
    delete process.env.MISSION_CONTROL_BYPASS_AUTH;
    delete process.env.MISSION_CONTROL_SESSION_SECRET;
    delete process.env.MISSION_CONTROL_ADMIN_KEY;

    const response = await GET(
      new Request("http://localhost/api/gateway/v1/missions"),
      context(["v1", "missions"]),
    );

    expect(response.status).toBe(503);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("refuses a body over the limit without calling the backend, with or without a length", async () => {
    vi.stubEnv("STUDIO_MAX_REQUEST_BYTES", "1000");
    let sent = 0;
    const endless = new ReadableStream<Uint8Array>({
      pull(controller) {
        sent += 100;
        controller.enqueue(new Uint8Array(100));
      },
    });
    const url = "http://localhost/api/gateway/v1/productions";
    const requests = [
      new Request(url, { method: "POST", body: "{}", headers: { "content-length": "1001" } }),
      new Request(url, { method: "POST", body: endless, duplex: "half" } as RequestInit),
    ];
    fetchMock.mockClear();
    for (const request of requests) {
      const response = await POST(request, context(["v1", "productions"]));
      expect(response.status).toBe(413);
      await expect(response.json()).resolves.toEqual({
        detail: "This request is too large. The most accepted here is 1000 bytes.",
      });
    }
    expect(sent).toBeLessThan(2000);
    expect(fetchMock).not.toHaveBeenCalled();
    vi.unstubAllEnvs();
  });

  it("takes 2 MB unless the setting says otherwise", async () => {
    fetchMock.mockImplementation(async () => Response.json({ ok: true }));
    const url = "http://localhost/api/gateway/v1/productions";
    const send = (size: number) =>
      POST(new Request(url, { method: "POST", body: "x".repeat(size) }), context(["v1", "productions"]));
    expect((await send(2 * 1024 * 1024)).status).toBe(200);
    const forwarded = fetchMock.mock.lastCall?.[1]?.body as ArrayBuffer;
    expect(forwarded.byteLength).toBe(2 * 1024 * 1024);
    expect((await send(2 * 1024 * 1024 + 1)).status).toBe(413);
  });

  describe("the reference number", () => {
    const REFERENCE = "k7f3-92qd-4m8x";
    const url = "http://localhost/api/gateway/v1/productions?q=secret-word";
    const ask = (method: "GET" | "POST", reference?: string) =>
      (method === "GET" ? GET : POST)(
        new Request(url, {
          method,
          body: method === "POST" ? '{"title":"secret-title"}' : undefined,
          headers: reference === undefined ? {} : { "X-Request-Id": reference },
        }),
        context(["v1", "productions"]),
      );
    const forwarded = () => new Headers(fetchMock.mock.lastCall![1]!.headers).get("x-request-id");
    let lines: Array<Record<string, unknown>>;

    beforeEach(() => {
      lines = [];
      const keep = (line: string) => void lines.push(JSON.parse(line) as Record<string, unknown>);
      vi.spyOn(console, "log").mockImplementation(keep);
      vi.spyOn(console, "error").mockImplementation(keep);
      fetchMock.mockImplementation(async () => Response.json({ ok: true }));
    });

    it("goes on to the gateway, into the answer and into one log line", async () => {
      const response = await ask("POST", REFERENCE);
      expect(forwarded()).toBe(REFERENCE);
      expect(response.headers.get("x-correlation-id")).toBe(REFERENCE);
      expect(lines).toEqual([
        expect.objectContaining({
          service: "mission-control", request_id: REFERENCE, event: "request",
          method: "POST", path: "/api/gateway/v1/productions", status: 200, level: "INFO",
        }),
      ]);
      expect(JSON.stringify(lines)).not.toContain("secret");
    });

    it.each([undefined, "", "two words", "x".repeat(200)])("is made here when the caller's is %j", async (given) => {
      const response = await ask("GET", given);
      expect(forwarded()).toMatch(/^[2-9a-z]{4}-[2-9a-z]{4}-[2-9a-z]{4}$/);
      expect(response.headers.get("x-correlation-id")).toBe(forwarded());
      expect(lines).toEqual([]); // a page reads all the time
    });

    it("is in the console's own error, with why in the log and not on the page", async () => {
      fetchMock.mockRejectedValueOnce(new TypeError("fetch failed at 10.0.0.7", { cause: { code: "ECONNREFUSED" } }));
      const response = await ask("GET", REFERENCE);
      expect(response.status).toBe(503);
      expect(await response.json()).toMatchObject({ request_id: REFERENCE });
      expect(lines).toEqual([
        expect.objectContaining({ request_id: REFERENCE, event: "gateway_failed", error: "TypeError ECONNREFUSED" }),
        expect.objectContaining({ request_id: REFERENCE, event: "request", status: 503, level: "ERROR" }),
      ]);
      expect(JSON.stringify(lines)).not.toContain("10.0.0.7");
    });
  });

  it("forwards a successful upstream response with its status", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const response = await GET(
      new Request("http://localhost/api/gateway/health"),
      context(["health"]),
    );

    expect(response.status).toBe(200);
    await expect(response.json()).resolves.toEqual({ ok: true });
  });

  it("propagates a 404 from the backend instead of masking it as 200", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "Mission not found." }), {
        status: 404,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const response = await GET(
      new Request("http://localhost/api/gateway/v1/missions/missing"),
      context(["v1", "missions", "missing"]),
    );

    expect(response.status).toBe(404);
    await expect(response.json()).resolves.toEqual({ detail: "Mission not found." });
  });

  it("propagates a 500 from the backend", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "boom" }), {
        status: 500,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const response = await POST(
      new Request("http://localhost/api/gateway/v1/missions", { method: "POST", body: "{}" }),
      context(["v1", "missions"]),
    );

    expect(response.status).toBe(500);
  });

  it("says the studio is still working when the answer takes too long", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    fetchMock.mockRejectedValueOnce(
      new TypeError("fetch failed", { cause: { code: "UND_ERR_HEADERS_TIMEOUT" } }),
    );

    const response = await GET(new Request("http://localhost/api/gateway/health"), context(["health"]));

    expect(response.status).toBe(504);
    expect(((await response.json()) as { detail: string }).detail).toContain("still working");
  });

  it("returns 503 with a detail message when the backend is unreachable", async () => {
    fetchMock.mockRejectedValueOnce(new Error("ECONNREFUSED"));

    const response = await GET(
      new Request("http://localhost/api/gateway/health"),
      context(["health"]),
    );

    expect(response.status).toBe(503);
    const body = (await response.json()) as { detail?: string };
    expect(body.detail).toContain("Local runtime gateway is unavailable");
  });

  describe("provider keys for a step that calls models", () => {
    afterEach(async () => {
      await deleteVaultSlot("ACTIVE-LLM-ROUTE");
    });

    it("injects the operator's active LLM route alongside provider keys with the step", async () => {
      await upsertVaultSlot("ACTIVE-LLM-ROUTE", "anthropic", "active-route", "claude-opus-5-5");
      fetchMock.mockResolvedValueOnce(
        new Response(JSON.stringify({ mission_id: "mission-1" }), { status: 201 }),
      );

      await POST(
        new Request("http://localhost/api/gateway/v1/productions/p1/script", {
          method: "POST",
          body: JSON.stringify({ prompt: "build a thing" }),
        }),
        context(["v1", "productions", "p1", "script"]),
      );

      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [, init] = fetchMock.mock.calls[0];
      const sentPayload = JSON.parse(new TextDecoder().decode(init?.body as ArrayBuffer)) as {
        vault?: Record<string, unknown>;
      };
      expect(sentPayload.vault?.llm_provider).toBe("anthropic");
      expect(sentPayload.vault?.llm_model).toBe("claude-opus-5-5");
    });

    it("omits llm_provider/llm_model when no active route is configured", async () => {
      fetchMock.mockResolvedValueOnce(
        new Response(JSON.stringify({ mission_id: "mission-1" }), { status: 201 }),
      );

      await POST(
        new Request("http://localhost/api/gateway/v1/productions/p1/script", {
          method: "POST",
          body: JSON.stringify({ prompt: "build a thing" }),
        }),
        context(["v1", "productions", "p1", "script"]),
      );

      const [, init] = fetchMock.mock.calls[0];
      const sentPayload = JSON.parse(new TextDecoder().decode(init?.body as ArrayBuffer)) as {
        vault?: Record<string, unknown>;
      };
      expect(sentPayload.vault).not.toHaveProperty("llm_provider");
      expect(sentPayload.vault).not.toHaveProperty("llm_model");
    });

    it("forwards AGENT-*-API-KEY provider keys and per-agent model overrides with the step", async () => {
      await upsertVaultSlot("STUDIO-10-ART-REVIEWER-API-KEY", "gemini", "AIza-audit-123456", "gemini-4-carbon");
      await upsertVaultSlot("STUDIO-01-PRODUCER-API-KEY", "gemini", "AIza-pm-123456", "gemini-4-tiered");
      fetchMock.mockResolvedValueOnce(
        new Response(JSON.stringify({ mission_id: "mission-2" }), { status: 201 }),
      );

      try {
        await POST(
          new Request("http://localhost/api/gateway/v1/productions/p1/script", {
            method: "POST",
            body: JSON.stringify({ prompt: "build a game" }),
          }),
          context(["v1", "productions", "p1", "script"]),
        );

        const [, init] = fetchMock.mock.calls[0];
        const sentPayload = JSON.parse(new TextDecoder().decode(init?.body as ArrayBuffer)) as {
          vault?: Record<string, unknown>;
        };
        // listVaultSlots() sorts by slot_id, so STUDIO-01-PRODUCER-API-KEY is selected first.
        expect(sentPayload.vault?.gemini_api_key).toBe("AIza-pm-123456");
        const routes = JSON.parse(String(sentPayload.vault?.agent_routes_json ?? "{}")) as Record<
          string,
          { provider: string; model: string }
        >;
        expect(routes).toEqual({
          "STUDIO-10-ART-REVIEWER": { provider: "gemini", model: "gemini-4-carbon" },
        });
      } finally {
        await deleteVaultSlot("STUDIO-10-ART-REVIEWER-API-KEY");
        await deleteVaultSlot("STUDIO-01-PRODUCER-API-KEY");
      }
    });

    it("adds vault keys to model-backed production steps only", async () => {
      await upsertVaultSlot("GEMINI-API-KEY", "gemini", "AIza-studio-123456", "");
      try {
        for (const path of [
          ["v1", "productions", "prod-1", "producer"],
          ["v1", "productions", "prod-1", "produce"],
          ["v1", "productions", "prod-1", "changes"],
          ["v1", "productions", "prod-1", "apply-changes"],
          ["v1", "studio", "benchmark"],
        ]) {
          fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ ok: true }), { status: 200 }));
          await POST(
            new Request(`http://localhost/api/gateway/${path.join("/")}`, {
              method: "POST",
              body: JSON.stringify({ message: "hi" }),
            }),
            context(path),
          );
          const [, init] = fetchMock.mock.calls[fetchMock.mock.calls.length - 1];
          const sent = JSON.parse(new TextDecoder().decode(init?.body as ArrayBuffer)) as {
            message?: string;
            vault?: Record<string, unknown>;
          };
          expect(sent.message).toBe("hi");
          expect(sent.vault?.gemini_api_key).toBe("AIza-studio-123456");
        }
        fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ ok: true }), { status: 200 }));
        await POST(
          new Request("http://localhost/api/gateway/v1/productions/prod-1/review", {
            method: "POST",
            body: JSON.stringify({ decision: "approve" }),
          }),
          context(["v1", "productions", "prod-1", "review"]),
        );
        const [, reviewInit] = fetchMock.mock.calls[fetchMock.mock.calls.length - 1];
        expect(new TextDecoder().decode(reviewInit?.body as ArrayBuffer)).not.toContain("vault");
        const bad = await POST(
          new Request("http://localhost/api/gateway/v1/productions/prod-1/script", {
            method: "POST",
            body: "[1]",
          }),
          context(["v1", "productions", "prod-1", "script"]),
        );
        expect(bad.status).toBe(400);
        const broken = await POST(
          new Request("http://localhost/api/gateway/v1/productions/prod-1/script", {
            method: "POST",
            body: "{not json",
          }),
          context(["v1", "productions", "prod-1", "script"]),
        );
        expect(broken.status).toBe(400);
      } finally {
        await deleteVaultSlot("GEMINI-API-KEY");
      }
    });

    it("rejects traversal and SSRF path segments with 400 before forwarding", async () => {
      const { GET } = await import("./route");
      const traversalRes = await GET(
        new Request("http://localhost/api/gateway/..%2Fetc%2Fpasswd", { method: "GET" }),
        context(["..", "etc", "passwd"]),
      );
      expect(traversalRes.status).toBe(400);

      const doubleSlashRes = await GET(
        new Request("http://localhost/api/gateway//evil.com", { method: "GET" }),
        context(["", "evil.com"]),
      );
      expect(doubleSlashRes.status).toBe(400);

      const externalOriginRes = await GET(
        new Request("http://localhost/api/gateway/https%3A%2F%2Fevil.com", { method: "GET" }),
        context(["https://evil.com"]),
      );
      expect(externalOriginRes.status).toBe(400);
      expect(fetchMock).not.toHaveBeenCalled();
    });

    it("returns 400 on invalid JSON for such a step without forwarding", async () => {
      const response = await POST(
        new Request("http://localhost/api/gateway/v1/productions/p1/script", {
          method: "POST",
          body: "{not-json",
        }),
        context(["v1", "productions", "p1", "script"]),
      );
      expect(response.status).toBe(400);
      expect(fetchMock).not.toHaveBeenCalled();
    });

    it("does not swap in the studio's own key when the operator key may not do something", async () => {
      await upsertVaultSlot("OPERATOR-API-KEY", "operator", "read-only-key");
      fetchMock.mockResolvedValueOnce(Response.json({ detail: "not allowed" }, { status: 403 }));
      try {
        const response = await POST(
          new Request("http://localhost/api/gateway/v1/productions", { method: "POST", body: "{}" }),
          context(["v1", "productions"]),
        );
        expect(response.status).toBe(403);
        expect(fetchMock).toHaveBeenCalledTimes(1);
      } finally {
        await deleteVaultSlot("OPERATOR-API-KEY");
      }
    });

    it("injects ORCHESTRATOR_ADMIN_API_KEY for /v1/maintenance admin endpoints", async () => {
      const prevAdminKey = process.env.ORCHESTRATOR_ADMIN_API_KEY;
      process.env.ORCHESTRATOR_ADMIN_API_KEY = "admin-secret-xyz";
      await upsertVaultSlot("OPERATOR-API-KEY", "operator", "operator-only-key");
      fetchMock.mockResolvedValueOnce(
        new Response(JSON.stringify({ ok: true }), {
          status: 200,
          headers: { "content-type": "application/json" },
        }),
      );

      try {
        const response = await POST(
          new Request("http://localhost/api/gateway/v1/maintenance/diagnostics", {
            method: "POST",
          }),
          context(["v1", "maintenance", "diagnostics"]),
        );
        expect(response.status).toBe(200);
        const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
        const forwardedHeaders = new Headers(init.headers);
        expect(forwardedHeaders.get("x-api-key")).toBe("admin-secret-xyz");
      } finally {
        await deleteVaultSlot("OPERATOR-API-KEY");
        if (prevAdminKey === undefined) {
          delete process.env.ORCHESTRATOR_ADMIN_API_KEY;
        } else {
          process.env.ORCHESTRATOR_ADMIN_API_KEY = prevAdminKey;
        }
      }
    });
  });
});

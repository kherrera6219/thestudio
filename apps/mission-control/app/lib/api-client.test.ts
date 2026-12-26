import {
  ApiError,
  chapterTimestamp,
  createStudioProduction,
  cleanupStudioMedia,
  getStudioActs,
  reviewStudioAct,
  getStudioBible,
  getStudioStatusSheet,
  searchStudioReferences,
  studioMasterLabel,
  type StudioMaster,
  errorWords,
  fetchJson,
  getGatewayReadyState,
  missionStateStreamUrl,
  missionApiUrl,
  parseLiveStateStreamMessage,
  toDisplayError,
  updateAlertState,
  pruneAuditTables,
} from "./api-client";
import { master as anyMaster } from "./test/fixtures";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

describe("api-client", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("builds mission API URLs with default base", () => {
    expect(missionApiUrl("/health")).toBe("/api/gateway/health");
  });

  it("uses the Next.js proxy even when a renderer electronAPI is present", () => {
    vi.stubGlobal("window", { electronAPI: { platform: "win32" } });
    expect(missionApiUrl("/v1/missions")).toBe("/api/gateway/v1/missions");
  });

  it("builds mission stream URLs with optional filters", () => {
    expect(missionStateStreamUrl()).toBe("/api/gateway/v1/stream/state");
    expect(missionStateStreamUrl({ missionId: "mission-1" })).toBe(
      "/api/gateway/v1/stream/state?mission_id=mission-1",
    );
    expect(
      missionStateStreamUrl({
        missionId: "mission-1",
        includeAgentEvents: false,
      }),
    ).toBe(
      "/api/gateway/v1/stream/state?mission_id=mission-1&include_agent_events=false",
    );
  });

  it("parses live stream message payloads", () => {
    const parsed = parseLiveStateStreamMessage(
      JSON.stringify({
        stream_id: "1-0",
        event_type: "MISSION_RUNNING",
        mission_id: "mission-1",
        state: "RUNNING",
        topic: "fusion.requested",
        producer: "orchestrator",
        created_at: "2026-03-04T00:00:00+00:00",
        payload: { mission_id: "mission-1" },
      }),
    );
    expect(parsed?.event_type).toBe("MISSION_RUNNING");
    expect(parseLiveStateStreamMessage("not json")).toBeNull();
  });

  it("parses successful JSON responses", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const payload = await fetchJson<{ ok: boolean }>("http://example.com/health", {
      method: "GET",
    });

    expect(payload).toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const call = fetchMock.mock.calls[0];
    expect(call[0]).toBe("http://example.com/health");
    expect(call[1]?.cache).toBe("no-store");
    expect(call[1]?.headers).toMatchObject({ "Content-Type": "application/json" });
  });

  it("clears the request timeout after fetch resolves", async () => {
    const clearTimeoutSpy = vi.spyOn(globalThis, "clearTimeout");
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    await fetchJson<{ ok: boolean }>("http://example.com/health", {
      method: "GET",
    });

    expect(clearTimeoutSpy).toHaveBeenCalledTimes(1);
  });

  it("throws an ApiError carrying the upstream status for proxied backend errors", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "Mission not found." }), {
        status: 404,
        headers: { "Content-Type": "application/json" },
      }),
    );

    await expect(fetchJson("/api/gateway/v1/missions/missing", { method: "GET" })).rejects.toEqual(
      expect.objectContaining({
        message: "Mission not found.",
        statusCode: 404,
      }),
    );
  });

  it("normalizes aborted requests into actionable timeout errors", async () => {
    fetchMock.mockRejectedValueOnce(new DOMException("signal is aborted without reason", "AbortError"));

    await expect(fetchJson("/api/gateway/v1/slow", { method: "GET" })).rejects.toEqual(
      expect.objectContaining({
        message: "The local runtime took too long to respond.",
        statusCode: 408,
        errorCode: "LOCAL_RUNTIME_REQUEST_TIMEOUT",
      }),
    );
  });

  it("posts alert state updates so Acknowledge/Mark Resolved persist past a refresh", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({ alert_id: "productions-waiting-on-you", state: "acknowledged" }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    const result = await updateAlertState("productions-waiting-on-you", "acknowledged");

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/gateway/v1/operations/alerts/productions-waiting-on-you/state",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ state: "acknowledged" }),
      }),
    );
    expect(result).toEqual({ alert_id: "productions-waiting-on-you", state: "acknowledged" });
  });

  describe("the key of an action", () => {
    const keys = () => fetchMock.mock.calls.map(([, init]) => new Headers(init?.headers).get("Idempotency-Key"));
    const answer = (status: number, headers: Record<string, string> = {}) =>
      Response.json(status < 300 ? { production_id: "p1" } : { detail: "no" }, { status, headers });
    const make = () => createStudioProduction("Boat");
    const lost = () => fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));

    beforeEach(() => {
      fetchMock.mockReset();
      vi.useFakeTimers({ shouldAdvanceTime: true, advanceTimeDelta: 200 });
    });
    afterEach(() => void vi.useRealTimers());

    it("is new for each action, and not sent when only reading", async () => {
      fetchMock.mockImplementation(async () => answer(201));
      await make();
      await make();
      await createStudioProduction("Kite");
      const [first, second, other] = keys();
      expect(first).toMatch(/^[0-9a-f]{32}$/);
      expect(new Set([first, second, other]).size).toBe(3);
      await fetchJson("/api/gateway/health");
      expect(keys()[3]).toBeNull();
    });

    it("stays the same after a lost connection, by itself and when the person tries again", async () => {
      lost();
      lost();
      await expect(make()).rejects.toThrow("Failed to fetch");
      fetchMock.mockResolvedValueOnce(answer(201)).mockResolvedValueOnce(answer(201));
      await make();
      await make();
      const [first, again, retried, next] = keys();
      expect([again, retried]).toEqual([first, first]);
      expect(next).not.toBe(first);
    });

    it("waits for the answer when the first request still runs", async () => {
      fetchMock
        .mockResolvedValueOnce(answer(409, { "Retry-After": "3" }))
        .mockResolvedValueOnce(answer(201, { "Idempotency-Replayed": "true" }));
      await expect(make()).resolves.toEqual({ production_id: "p1" });
      const [first, second] = keys();
      expect(second).toBe(first);
    });

    it.each([
      ["a refusal", 409, {}, false],
      ["a failure that spent nothing", 502, {}, true],
      ["a failure after money may have been spent", 502, { "Idempotency-Replayed": "false" }, false],
    ])("after %s", async (_, status, headers, kept) => {
      fetchMock.mockImplementation(async () => answer(status, headers));
      await expect(make()).rejects.toThrow("no");
      await expect(make()).rejects.toThrow("no");
      const [first, second] = keys();
      expect(second === first).toBe(kept);
      // Nothing of this is left for the next test.
      fetchMock.mockImplementation(async () => answer(201));
      await make();
    });
  });

  it("maps 429 responses to friendly ApiError messages", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response("{}", {
        status: 429,
        headers: { "Content-Type": "application/json" },
      }),
    );

    await expect(fetchJson("http://example.com/rate-limited", { method: "GET" })).rejects.toEqual(
      expect.objectContaining({
        message: "Rate limit exceeded. Retry shortly.",
        statusCode: 429,
      }),
    );
  });

  it("parses a structured FactoryError payload into ApiError fields", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          detail: {
            user_message: "A file failed its integrity check.",
            recovery_action: "Restore a trusted backup.",
            error_code: "FACTORY-INTEGRITY-001",
          },
        }),
        { status: 400, headers: { "Content-Type": "application/json" } },
      ),
    );

    await expect(
      fetchJson("http://example.com/load", { method: "GET" }),
    ).rejects.toEqual(
      expect.objectContaining({
        message: "A file failed its integrity check.",
        statusCode: 400,
        errorCode: "FACTORY-INTEGRITY-001",
        recoveryAction: "Restore a trusted backup.",
      }),
    );
  });

  describe("the error format of the services", () => {
    const refused = async (status: number, detail: unknown, error: object): Promise<ApiError> => {
      const body = JSON.stringify({ detail, error: { request_id: "req-1", ...error } });
      fetchMock.mockResolvedValueOnce(new Response(body, { status }));
      return fetchJson("http://example.com/x").then(
        () => expect.unreachable("it was refused"),
        (cause: ApiError) => cause,
      );
    };

    it("gives the message, the next step, the code and the request id", async () => {
      const error = await refused(409, "script is running", {
        code: "production_busy",
        message: "script is running",
        next_step: "Wait until that work is done, or stop it first.",
      });
      expect(error).toMatchObject({
        message: "script is running",
        statusCode: 409,
        errorCode: "production_busy",
        recoveryAction: "Wait until that work is done, or stop it first.",
        requestId: "req-1",
      });
      expect(errorWords(error, "no")).toBe("script is running. Wait until that work is done, or stop it first. Reference: req-1");
    });

    it("keeps the better words the console already had", async () => {
      const step = { code: "x", message: "General words.", next_step: "Settle them, then lock it." };
      const brief = await refused(409, { message: "The brief is not ready", brief_issues: ["No length", "No idea"] }, step);
      expect(errorWords(brief, "no")).toBe("The brief is not ready: No length; No idea. Settle them, then lock it. Reference: req-1");
      const away = await refused(503, "orchestrator unavailable", { ...step, code: "service_unavailable" });
      expect(away).toMatchObject({ errorCode: "ORCHESTRATOR_UNREACHABLE", requestId: "req-1" });
      const fields = await refused(422, [{ loc: ["body", "title"], msg: "too short" }], step);
      expect(fields).toMatchObject({ message: "Validation failed: body.title: too short" });
      const key = await refused(401, "missing x-api-key", { ...step, code: "key_missing" });
      expect(key.errorCode).toBe("MISSION_CONTROL_API_KEY_REQUIRED");
    });

    it("does not take a provider's missing key for one of its own", async () => {
      const message = "xAI needs an API key";
      const error = await refused(503, message, { code: "provider_not_set_up", message, next_step: "Add it in Settings." });
      expect(errorWords(error, "no")).toBe("xAI needs an API key. Add it in Settings. Reference: req-1");
    });

    it("uses the answer's words when the detail has none", async () => {
      const error = await refused(500, null, { code: "unexpected", message: "Something broke.", next_step: "Try again." });
      expect(errorWords(error, "no")).toBe("Something broke. Try again. Reference: req-1");
    });

    it("names the request's own number when the answer has none, or never came", async () => {
      const sent = () => new Headers(fetchMock.mock.calls.at(-1)![1]!.headers).get("X-Request-Id")!;
      const caught = () => fetchJson("http://example.com/x").catch((cause: ApiError) => cause) as Promise<ApiError>;
      fetchMock.mockResolvedValueOnce(new Response("<html>", { status: 502 }));
      const strange = await caught();
      expect(strange.requestId).toMatch(/^[2-9a-z]{4}-[2-9a-z]{4}-[2-9a-z]{4}$/);
      expect(strange.requestId).toBe(sent());
      fetchMock.mockRejectedValueOnce(new DOMException("aborted", "AbortError"));
      const late = await caught();
      expect(errorWords(late, "no")).toBe(
        `The local runtime took too long to respond. Wait for the runtime to finish warming up, then retry the request. Reference: ${sent()}`,
      );
      fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
      expect(errorWords(await caught(), "no")).toBe(`Failed to fetch. Reference: ${sent()}`);
      expect(toDisplayError(strange).reference).toBe(strange.requestId);
    });

    it("sends one action again under the same number", async () => {
      fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
      fetchMock.mockResolvedValueOnce(new Response("{}"));
      await fetchJson("http://example.com/x", { method: "POST", body: "{}" });
      const [first, second] = fetchMock.mock.calls.slice(-2).map(([, init]) => new Headers(init!.headers).get("X-Request-Id"));
      expect(first).toBeTruthy();
      expect(second).toBe(first);
    });

    it("says each thing once, and nothing made up", () => {
      expect(errorWords(new ApiError("Try again.", 500, { recoveryAction: "Try again." }), "no")).toBe("Try again.");
      expect(errorWords(new Error("boom"), "no")).toBe("boom");
      expect(errorWords("text", "no")).toBe("no");
    });
  });

  it("toDisplayError renders structured ApiError into the four-line shape", () => {
    const err = new ApiError("A file failed its integrity check.", 400, {
      errorCode: "FACTORY-INTEGRITY-001",
      recoveryAction: "Restore a trusted backup.",
    });
    expect(toDisplayError(err)).toEqual({
      whatHappened: "A file failed its integrity check.",
      whatYouCanDo: "Restore a trusted backup.",
      errorCode: "FACTORY-INTEGRITY-001",
    });
  });

  it("toDisplayError falls back for plain errors and strings", () => {
    expect(toDisplayError(new Error("boom")).whatHappened).toBe("boom");
    expect(toDisplayError("bad").whatHappened).toBe("bad");
    expect(toDisplayError(new Error("boom")).errorCode).toBeUndefined();
  });

  it("returns readiness details when gateway returns an API error", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "orchestrator unavailable" }), {
        status: 503,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const ready = await getGatewayReadyState();
    expect(ready).toEqual({
      ready: false,
      detail: "The orchestrator service is not reachable.",
    });
  });

  it("parses FastAPI 422 validation arrays into actionable ApiError fields", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          detail: [
            {
              type: "value_error",
              loc: ["body", "metadata"],
              msg: "Value error, metadata exceeds maximum allowed size of 4096 bytes",
            },
          ],
        }),
        { status: 422, headers: { "Content-Type": "application/json" } },
      ),
    );

    await expect(fetchJson("http://example.com/missions", { method: "POST" })).rejects.toEqual(
      expect.objectContaining({
        message:
          "Validation failed: body.metadata: Value error, metadata exceeds maximum allowed size of 4096 bytes",
        statusCode: 422,
        errorCode: "REQUEST_VALIDATION_FAILED",
        recoveryAction: "Review the highlighted request fields and retry.",
      }),
    );
  });

  it("returns a fallback readiness message on non-ApiError exceptions", async () => {
    fetchMock.mockRejectedValueOnce(new Error("network down"));

    const ready = await getGatewayReadyState();
    expect(ready).toEqual({
      ready: false,
      detail: "Readiness check failed.",
    });
  });

  it("keeps ApiError status codes attached", () => {
    const error = new ApiError("failed", 418);
    expect(error.statusCode).toBe(418);
  });

  it("posts to prune-audit with optional retention_days", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          generated_at: "2026-10-26T00:00:00Z",
          retention_days: 30,
          total_rows_deleted: 15,
          tables: [{ table_name: "mission_state_events", rows_deleted: 15 }],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    const result = await pruneAuditTables(30);
    expect(result.total_rows_deleted).toBe(15);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/gateway/v1/maintenance/prune-audit?retention_days=30",
      expect.objectContaining({ method: "POST" }),
    );
  });
});

describe("episode screening helpers", () => {
  const master = (metadata: StudioMaster["metadata"]) => anyMaster("a1", {}, { role: "youtube", metadata });

  it("labels cutdowns by their own label and masters by platform", () => {
    expect(studioMasterLabel(master({ platform: "youtube", aspect_ratio: "16:9" }))).toBe("YouTube 16:9");
    expect(studioMasterLabel(master({}))).toBe("YouTube");
    expect(
      studioMasterLabel(master({
        platform: "youtube_shorts", aspect_ratio: "9:16",
        cutdown: { key: "cutdown-1", label: "Teaser (opening)", duration_s: 60, shot_ids: [] },
      })),
    ).toBe("Teaser (opening) 9:16");
    expect(
      studioMasterLabel(master({ act: { number: 2, title: "Storm", duration_s: 600, shot_ids: [] } })),
    ).toBe("Act 2: Storm");
    expect(studioMasterLabel(master({ act: { number: 1, title: "", duration_s: 1, shot_ids: [] } }))).toBe("Act 1");
    expect(
      studioMasterLabel(master({ trailer: { label: "Trailer", duration_s: 90, shot_ids: [], acts: [1, 2] } })),
    ).toBe("Trailer");
  });

  it("formats chapter starts like YouTube", () => {
    expect(chapterTimestamp(0)).toBe("0:00");
    expect(chapterTimestamp(75.9)).toBe("1:15");
    expect(chapterTimestamp(3725)).toBe("1:02:05");
    expect(chapterTimestamp(-4)).toBe("0:00");
  });
});

describe("studio library calls", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("searches references and previews cleanup by default", async () => {
    const ok = (body: unknown) =>
      new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
    fetchMock.mockResolvedValueOnce(ok({ results: [{ asset_id: "a", score: 1 }] }));
    const hits = await searchStudioReferences(" paper boat ", { series: "Harbor Tales", kind: "character", limit: 5 });
    expect(hits[0].asset_id).toBe("a");
    expect(String(fetchMock.mock.calls[0][0])).toBe(
      "/api/gateway/v1/studio/references?q=paper+boat&series=Harbor+Tales&kind=character&limit=5",
    );
    fetchMock.mockResolvedValueOnce(ok({}));
    expect(await searchStudioReferences("")).toEqual([]);
    expect(String(fetchMock.mock.calls[1][0])).toBe("/api/gateway/v1/studio/references");
    fetchMock.mockResolvedValueOnce(ok({ dry_run: true, purge_count: 0 }));
    await cleanupStudioMedia("p 1");
    expect(String(fetchMock.mock.calls[2][0])).toBe("/api/gateway/v1/productions/p%201/cleanup");
    expect(fetchMock.mock.calls[2][1]?.body).toBe(JSON.stringify({ dry_run: true }));
    fetchMock.mockResolvedValueOnce(ok({ series: "Harbor Tales" }));
    expect((await getStudioBible("p1")).series).toBe("Harbor Tales");
    fetchMock.mockResolvedValueOnce(ok({ acts: [], waiting_on: [] }));
    expect((await getStudioActs("p1")).waiting_on).toEqual([]);
    expect(String(fetchMock.mock.calls[4][0])).toBe("/api/gateway/v1/productions/p1/acts");
    fetchMock.mockResolvedValueOnce(ok({ status: "in_review", acts: [] }));
    await reviewStudioAct("p1", 2, "changes", "more rain");
    expect(String(fetchMock.mock.calls[5][0])).toBe("/api/gateway/v1/productions/p1/acts/2/review");
    expect(fetchMock.mock.calls[5][1]?.body).toBe(JSON.stringify({ decision: "changes", notes: "more rain" }));
    fetchMock.mockResolvedValueOnce(ok({ stage: "In production" }));
    expect((await getStudioStatusSheet("p1")).stage).toBe("In production");
    expect(String(fetchMock.mock.calls[6][0])).toBe("/api/gateway/v1/productions/p1/status-sheet");
  });
});

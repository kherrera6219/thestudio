import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const listVaultSlots = vi.fn();
const upsertVaultSlot = vi.fn();
const updateVaultSlotMetadata = vi.fn();
const deleteVaultSlot = vi.fn();

vi.mock("../../lib/server/vault", () => ({
  listVaultSlots,
  upsertVaultSlot,
  updateVaultSlotMetadata,
  deleteVaultSlot,
  vaultProblem: async () => null,
}));

const ORIGINAL_BYPASS = process.env.MISSION_CONTROL_BYPASS_AUTH;
const ORIGINAL_SESSION_SECRET = process.env.MISSION_CONTROL_SESSION_SECRET;
const ORIGINAL_ADMIN_KEY = process.env.MISSION_CONTROL_ADMIN_KEY;

function request(method: string, body?: unknown): Request {
  return new Request("http://127.0.0.1:3000/api/vault", {
    method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

describe("vault route", () => {
  beforeEach(() => {
    process.env.MISSION_CONTROL_BYPASS_AUTH = "true";
  });

  afterEach(() => {
    listVaultSlots.mockReset();
    upsertVaultSlot.mockReset();
    updateVaultSlotMetadata.mockReset();
    deleteVaultSlot.mockReset();
    vi.resetModules();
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

  it("GET returns all vault slots for an authorized caller", async () => {
    listVaultSlots.mockResolvedValue([{ slot_id: "AGENT-01-PM-API-KEY" }]);
    const { GET } = await import("./route");

    const response = await GET(request("GET"));

    expect(response.status).toBe(200);
    const payload = (await response.json()) as { slots?: Array<Record<string, unknown>> };
    expect(payload.slots).toEqual([{ slot_id: "AGENT-01-PM-API-KEY" }]);
  });

  it("POST saves a vault slot for an authorized caller", async () => {
    upsertVaultSlot.mockResolvedValue({
      slot_id: "AGENT-01-PM-API-KEY",
      backend: "local-encrypted",
    });
    const { POST } = await import("./route");

    const response = await POST(
      request("POST", {
        slot_id: "AGENT-01-PM-API-KEY",
        provider: "anthropic",
        model: "claude-opus-4-8",
        secret: "sk-ant-test-123456",
      }),
    );

    expect(response.status).toBe(200);
    expect(upsertVaultSlot).toHaveBeenCalledWith(
      "AGENT-01-PM-API-KEY",
      "anthropic",
      "sk-ant-test-123456",
      "claude-opus-4-8",
    );
  });

  it("POST returns 400 when required fields are missing", async () => {
    const { POST } = await import("./route");

    const response = await POST(request("POST", { slot_id: "AGENT-01-PM-API-KEY" }));

    expect(response.status).toBe(400);
  });

  it("PATCH updates provider/model metadata for an authorized caller without requiring secret", async () => {
    updateVaultSlotMetadata.mockResolvedValue({
      slot_id: "AGENT-13-PODA-AUDIT-API-KEY",
      provider: "gemini",
      model: "gemini-4-carbon",
      status: "set",
    });
    const { PATCH } = await import("./route");

    const response = await PATCH(
      request("PATCH", {
        slot_id: "AGENT-13-PODA-AUDIT-API-KEY",
        provider: "gemini",
        model: "gemini-4-carbon",
      }),
    );

    expect(response.status).toBe(200);
    expect(updateVaultSlotMetadata).toHaveBeenCalledWith(
      "AGENT-13-PODA-AUDIT-API-KEY",
      "gemini",
      "gemini-4-carbon",
    );
  });

  it("DELETE removes a slot, and says what is wrong when it cannot", async () => {
    deleteVaultSlot.mockResolvedValueOnce(true).mockRejectedValueOnce(new Error("disk path /secret"));
    const { DELETE } = await import("./route");
    const slot = { slot_id: "OPENAI-API-KEY" };

    const removed = await DELETE(request("DELETE", slot));
    expect(await removed.json()).toEqual({ removed: true });
    expect(deleteVaultSlot).toHaveBeenCalledWith("OPENAI-API-KEY");

    const failed = await DELETE(request("DELETE", slot));
    expect(failed.status).toBe(400);
    expect(await failed.json()).toEqual({ detail: "Unable to delete vault record." });
    expect((await DELETE(request("DELETE", {}))).status).toBe(400);
  });

  it("tells the page why a key could not be saved or changed", async () => {
    upsertVaultSlot.mockRejectedValue(new Error("The key looks wrong."));
    updateVaultSlotMetadata.mockRejectedValue(new Error("There is no saved key."));
    const { POST, PATCH } = await import("./route");
    const key = { slot_id: "OPENAI-API-KEY", provider: "openai", secret: "x" };

    const saved = await POST(request("POST", key));
    expect(saved.status).toBe(400);
    expect(await saved.json()).toEqual({ detail: "The key looks wrong." });
    const changed = await PATCH(request("PATCH", key));
    expect(changed.status).toBe(400);
    expect(await changed.json()).toEqual({ detail: "There is no saved key." });
  });

  it("rejects GET/POST/PATCH/DELETE requests without vault authorization", async () => {
    // Regression: isAuthorizedVaultRequest existed but was never wired into
    // these route handlers -- any unauthenticated caller could list,
    // overwrite, or delete every vault secret (including OPERATOR-API-KEY).
    delete process.env.MISSION_CONTROL_BYPASS_AUTH;
    delete process.env.MISSION_CONTROL_SESSION_SECRET;
    delete process.env.MISSION_CONTROL_ADMIN_KEY;
    const { GET, POST, PATCH, DELETE } = await import("./route");

    const getResponse = await GET(request("GET"));
    expect(getResponse.status).toBe(401);
    expect(listVaultSlots).not.toHaveBeenCalled();

    const postResponse = await POST(
      request("POST", {
        slot_id: "AGENT-01-PM-API-KEY",
        provider: "anthropic",
        secret: "sk-ant-test-123456",
      }),
    );
    expect(postResponse.status).toBe(401);
    expect(upsertVaultSlot).not.toHaveBeenCalled();

    const patchResponse = await PATCH(
      request("PATCH", {
        slot_id: "AGENT-01-PM-API-KEY",
        provider: "gemini",
        model: "gemini-4-carbon",
      }),
    );
    expect(patchResponse.status).toBe(401);
    expect(updateVaultSlotMetadata).not.toHaveBeenCalled();

    const deleteResponse = await DELETE(request("DELETE", { slot_id: "AGENT-01-PM-API-KEY" }));
    expect(deleteResponse.status).toBe(401);
    expect(deleteVaultSlot).not.toHaveBeenCalled();
  });
});

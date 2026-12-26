"use client";

import { useEffect, useRef, useState } from "react";

import { Panel } from "../../components/panel";
import { StatusBadge, SystemMessage } from "../../components/status";
import { TechnicalName } from "../../components/technical-name";
import { errorWords, fetchJson } from "../../lib/api-client";
import { formatDateTime } from "../../lib/format";
import { MODEL_OPTIONS, modelOptionFor, type ModelOption } from "../../lib/model-options";
import { modelName, providerName } from "../../lib/names";
import { splitReference, withReference } from "../../lib/reference";
import { KEY_BADGES, isRoleKey, type KeyRow } from "./key-rows";

const CLOSE_AFTER_MS = 2000;

type TestAnswer = { valid?: boolean; reason?: string; live_checked?: boolean };

const change = (method: "POST" | "PATCH" | "DELETE", body: object) =>
  fetchJson("/api/vault", { method, body: JSON.stringify(body) });

/** Sets, tests or clears one key. It closes itself after a change. */
export function KeyForm({
  row,
  roleRows,
  onChanged,
  onClose,
}: {
  row: KeyRow;
  /** Every role's key, for giving all of them the same one. */
  roleRows: KeyRow[];
  onChanged: () => Promise<void>;
  onClose: () => void;
}) {
  const ofRole = isRoleKey(row.slotId);
  const [model, setModel] = useState<ModelOption["model"]>(() => modelOptionFor(row.model).model);
  const [typed, setTyped] = useState("");
  const [forAll, setForAll] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const closeTimerRef = useRef<number | undefined>(undefined);

  const option = modelOptionFor(model);
  const chosen = ofRole ? { provider: option.provider, model: option.model } : { provider: row.provider, model: row.model };
  const isSet = row.status === "set" || row.status === "expiring";

  useEffect(() => {
    inputRef.current?.focus({ preventScroll: true });
    // Once the form has its place below the table.
    const id = window.setTimeout(() => {
      document.getElementById("vault-edit-panel")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }, 50);
    return () => {
      window.clearTimeout(id);
      window.clearTimeout(closeTimerRef.current);
    };
  }, []);

  async function attempt(work: () => Promise<string>, fallback: string, thenClose = true) {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      setMessage(await work());
      if (thenClose) {
        window.clearTimeout(closeTimerRef.current);
        closeTimerRef.current = window.setTimeout(onClose, CLOSE_AFTER_MS);
        await onChanged();
      }
    } catch (reason) {
      setError(errorWords(reason, fallback));
    } finally {
      setBusy(false);
    }
  }

  /** Gives every role this key. Each keeps its own model, except the one that is open here. */
  async function saveForAll(secret: string): Promise<string> {
    let saved = 0;
    try {
      for (const target of roleRows) {
        const own = target.slotId === row.slotId ? chosen : { provider: target.provider, model: target.model };
        await change("POST", { slot_id: target.slotId, ...own, secret });
        saved += 1;
      }
    } catch (reason) {
      if (saved > 0) await onChanged();
      const [why, reference] = splitReference(errorWords(reason, "Unable to save the key."));
      throw new Error(
        withReference(
          `Saved the key for ${saved} of ${roleRows.length} roles, then stopped: ${why} Save again to finish.`,
          reference,
        ),
      );
    }
    return `Saved the key for ${roleRows.length} roles.`;
  }

  function save() {
    const secret = typed.trim();
    if (!secret && !forAll && ofRole && isSet) {
      return attempt(async () => {
        await change("PATCH", { slot_id: row.slotId, ...chosen });
        return `Changed the model of the ${row.name}.`;
      }, "Unable to change the model.");
    }
    if (secret.length < 8) {
      setError("A key has at least 8 characters. Paste the whole key.");
      return;
    }
    return attempt(async () => {
      const said = forAll ? await saveForAll(secret) : `Saved the ${row.name}.`;
      if (!forAll) await change("POST", { slot_id: row.slotId, ...chosen, secret });
      setTyped("");
      setForAll(false);
      return said;
    }, "Unable to save the key.");
  }

  const test = () =>
    attempt(
      async () => {
        const { valid, reason, live_checked: live } = await fetchJson<TestAnswer>("/api/vault/test", {
          method: "POST",
          body: JSON.stringify({ slot_id: row.slotId, ...chosen, secret: typed.trim() || undefined }),
        });
        return `${valid ? "Valid" : "Invalid"}: ${reason}${live ? " (asked the provider)" : " (looked only at its form)"}`;
      },
      "Unable to test the key.",
      false,
    );

  const clear = () =>
    attempt(async () => {
      await change("DELETE", { slot_id: row.slotId });
      setTyped("");
      return `Cleared the ${row.name}.`;
    }, "Unable to clear the key.");

  return (
    <Panel
      id="vault-edit-panel"
      title={`Configure: ${row.name}`}
      actions={
        <button type="button" className="secondary-button" onClick={onClose}>
          Close
        </button>
      }
    >
      <KeyFacts row={row} provider={chosen.provider} model={chosen.model} />
      {ofRole && (
        <>
          <label htmlFor="vault-model" style={{ display: "block", marginTop: "12px" }}>
            Model
            <select
              id="vault-model"
              value={model}
              onChange={(event) => setModel(modelOptionFor(event.target.value).model)}
              style={{ width: "100%", marginTop: "6px" }}
            >
              {MODEL_OPTIONS.map((one) => (
                <option key={one.model} value={one.model}>
                  {one.label}
                </option>
              ))}
            </select>
          </label>
          <p className="help-text" style={{ marginTop: "8px" }}>
            From {providerName(option.provider)}.{" "}
            <TechnicalName code={`${option.provider} / ${option.endpoint} / effort ${option.effort}`} />
          </p>
        </>
      )}
      <label htmlFor="vault-secret" style={{ display: "block", marginTop: "12px" }}>
        New key
      </label>
      <input
        ref={inputRef}
        id="vault-secret"
        type="password"
        value={typed}
        onChange={(event) => setTyped(event.target.value)}
        autoComplete="off"
        placeholder={ofRole && isSet ? "Leave blank to keep the saved key, or paste a new one" : `Paste the ${row.name}`}
        style={{ width: "100%", marginTop: "6px" }}
      />
      {ofRole ? (
        <label className="inline-toggle" style={{ marginLeft: 0, marginTop: "10px" }}>
          <input type="checkbox" checked={forAll} onChange={(event) => setForAll(event.target.checked)} /> Use this key
          for all {roleRows.length} roles
        </label>
      ) : null}
      <div className="inline-actions" style={{ marginTop: "12px" }}>
        <button type="button" onClick={() => void save()} disabled={busy}>
          {busy ? "Saving…" : "Save"}
        </button>
        <button type="button" className="secondary-button" onClick={() => void test()} disabled={busy}>
          Test
        </button>
        <button type="button" className="secondary-button" onClick={() => void clear()} disabled={busy}>
          Clear
        </button>
      </div>
      {message && (
        <SystemMessage tone="success" title="Done">
          {message}
        </SystemMessage>
      )}
      {error && (
        <SystemMessage tone="critical" title="That did not work">
          {error}
        </SystemMessage>
      )}
    </Panel>
  );
}

function KeyFacts({ row, provider, model }: { row: KeyRow; provider: string; model: string }) {
  const badge = KEY_BADGES[row.status];
  return (
    <ul className="summary-list">
      <li>
        <strong>Key</strong>
        <span>
          {row.name} <TechnicalName code={row.slotId} />
        </span>
      </li>
      <li>
        <strong>Provider</strong>
        <span>
          {providerName(provider)} <TechnicalName code={provider} />
        </span>
      </li>
      <li>
        <strong>Model</strong>
        <span>
          {modelName(model)} <TechnicalName code={model} />
        </span>
      </li>
      <li>
        <strong>Status</strong>
        <span>
          <StatusBadge tone={badge.tone}>{badge.words}</StatusBadge>
        </span>
      </li>
      <li>
        <strong>Change by</strong>
        <span>{row.expiresAt ? formatDateTime(row.expiresAt) : "n/a"}</span>
      </li>
      <li>
        <strong>Due for a change</strong>
        <span>{row.rotationDue ? "Yes" : "No"}</span>
      </li>
    </ul>
  );
}

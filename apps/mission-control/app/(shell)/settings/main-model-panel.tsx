"use client";

import { useEffect, useRef, useState } from "react";

import { Panel } from "../../components/panel";
import { SystemMessage } from "../../components/status";
import { TechnicalName } from "../../components/technical-name";
import { errorWords, fetchJson } from "../../lib/api-client";
import { MODEL_OPTIONS, type ModelOption } from "../../lib/model-options";
import { modelName, providerName } from "../../lib/names";
import type { SavedKey } from "./key-rows";

const GROUPS = [
  { label: "Models by role", options: MODEL_OPTIONS.filter((option) => option.tier === "Preset") },
  { label: "One model for every role", options: MODEL_OPTIONS.filter((option) => option.tier !== "Preset") },
];

/** Which model the crew thinks with, unless a role has one of its own. */
export function MainModelPanel({ current, onChanged }: { current: SavedKey | null; onChanged: () => Promise<void> }) {
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timerRef = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timerRef.current), []);

  async function choose(option: ModelOption) {
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      await fetchJson("/api/vault", {
        method: "POST",
        body: JSON.stringify({
          slot_id: "ACTIVE-LLM-ROUTE",
          provider: option.provider,
          model: option.model,
          // Not a key: this slot holds the choice only, and the vault wants a secret in each.
          secret: "active-route",
        }),
      });
      setMessage(`The main language model is now ${option.label}.`);
      window.clearTimeout(timerRef.current);
      timerRef.current = window.setTimeout(() => setMessage(null), 3000);
      await onChanged();
    } catch (reason) {
      setError(errorWords(reason, "Unable to change the main language model."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Panel title="Main language model">
      <p className="help-text">
        Choose a preset (<strong>Gemini Tiered</strong>, <strong>OpenAI Tiered</strong>, or{" "}
        <strong>Claude Tiered</strong>) to give each of the 38 roles a model that fits its work (
        <strong>T1 Flagship</strong> for lead creative roles; <strong>T2 Advanced</strong> for specialists;{" "}
        <strong>T4 Economy</strong> for routine steps). A key set for one role under API keys always goes first.
      </p>
      <p className="help-text">
        Google keeps prompts, their context and its answers for 55 days to look for misuse, also
        when the studio asks it not to store them or deletes a video request.
      </p>
      {GROUPS.map(({ label, options }, index) => (
        <div
          key={label}
          className="inline-actions"
          role="group"
          aria-label={label}
          style={{ ...(index === 0 ? { marginBottom: "10px" } : {}), flexWrap: "wrap" }}
        >
          {options.map((option) => {
            const isActive = current?.provider === option.provider && current.model === option.model;
            return (
              <button
                key={option.model}
                type="button"
                className={isActive ? "primary-button" : "secondary-button"}
                disabled={saving}
                aria-pressed={isActive}
                onClick={() => void choose(option)}
              >
                {option.label}
                {isActive ? " (active)" : ""}
              </button>
            );
          })}
        </div>
      ))}
      <p className="help-text">
        {current ? (
          <>
            In use: {providerName(current.provider)}, {modelName(current.model ?? "")}.{" "}
            <TechnicalName code={`${current.provider} / ${current.model}`} />
          </>
        ) : (
          "Nothing chosen here: the studio uses the model from its settings file."
        )}
      </p>
      <p className="help-text">
        The studio never changes this by itself. What it learns about models is advice only.
      </p>
      {message && (
        <SystemMessage tone="success" title="Changed">
          {message}
        </SystemMessage>
      )}
      {error && (
        <SystemMessage tone="critical" title="The main language model was not changed">
          {error}
        </SystemMessage>
      )}
    </Panel>
  );
}

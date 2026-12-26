"use client";

import { useSyncExternalStore } from "react";

import { Panel } from "../../components/panel";
import { showTechnicalNames, useTechnicalNames } from "../../components/technical-name";
import { applyTheme, readTheme, THEMES, type Theme } from "../../lib/theme";

const LABELS: Record<Theme, string> = {
  dark: "Dark",
  light: "Light",
  system: "Use Windows setting",
};

const CHANGED = "studio-theme-changed";

function subscribe(onChange: () => void): () => void {
  window.addEventListener(CHANGED, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(CHANGED, onChange);
    window.removeEventListener("storage", onChange);
  };
}

export function AppearancePanel() {
  const theme = useSyncExternalStore(subscribe, readTheme, () => "dark" as const);
  const technical = useTechnicalNames();

  return (
    <Panel title="Appearance">
      <div className="filter-tabs" role="group" aria-label="Color mode">
        {THEMES.map((option) => (
          <button
            key={option}
            type="button"
            className={option === theme ? "active" : ""}
            aria-pressed={option === theme}
            onClick={() => {
              applyTheme(option);
              window.dispatchEvent(new Event(CHANGED));
            }}
          >
            {LABELS[option]}
          </button>
        ))}
      </div>
      <label className="inline-toggle" style={{ marginLeft: 0, marginTop: "12px" }}>
        <input type="checkbox" checked={technical} onChange={(event) => showTechnicalNames(event.target.checked)} />{" "}
        Show technical names
      </label>
      <p className="help-text">For support: shows the studio&apos;s own codes beside the plain names.</p>
    </Panel>
  );
}

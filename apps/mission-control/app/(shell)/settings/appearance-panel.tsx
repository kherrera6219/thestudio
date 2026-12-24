"use client";

import { useSyncExternalStore } from "react";

import { Panel } from "../../components/panel";
import { applyTheme, readTheme, THEMES, type Theme } from "../../lib/theme";

const LABELS: Record<Theme, string> = {
  system: "Use Windows setting",
  light: "Light",
  dark: "Dark",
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
  const theme = useSyncExternalStore(subscribe, readTheme, () => "system" as const);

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
    </Panel>
  );
}

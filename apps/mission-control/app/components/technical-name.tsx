"use client";

import { useSyncExternalStore } from "react";

const KEY = "studio-technical-names";
const CHANGED = "studio-technical-names-changed";

function subscribe(onChange: () => void): () => void {
  window.addEventListener(CHANGED, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(CHANGED, onChange);
    window.removeEventListener("storage", onChange);
  };
}

function read(): boolean {
  try {
    return window.localStorage.getItem(KEY) === "1";
  } catch {
    return false;
  }
}

export function showTechnicalNames(on: boolean): void {
  try {
    if (on) window.localStorage.setItem(KEY, "1");
    else window.localStorage.removeItem(KEY);
  } catch {
    // Storage is blocked: the plain names stay.
  }
  window.dispatchEvent(new Event(CHANGED));
}

/** Whether the person asked to see the studio's own codes beside the plain names. Off by default. */
export function useTechnicalNames(): boolean {
  return useSyncExternalStore(subscribe, read, () => false);
}

/** The code the studio stores for what is named beside it. Nothing unless it was asked for. */
export function TechnicalName({ code }: { code: string | null | undefined }) {
  const shown = useTechnicalNames();
  return shown && code ? <code className="technical-name">{code}</code> : null;
}

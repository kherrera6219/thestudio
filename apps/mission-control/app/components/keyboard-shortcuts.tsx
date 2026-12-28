"use client";

import { useEffect, useId, useRef, useState } from "react";
import { usePathname, useRouter } from "next/navigation";

import { useDialogFocus } from "../lib/use-dialog-focus";

type ShortcutEntry = {
  combo: string;
  action: string;
};

const SHORTCUTS: ShortcutEntry[] = [
  { combo: "Ctrl+N", action: "Open Productions" },
  { combo: "Ctrl+D", action: "Open Home" },
  { combo: "Ctrl+M", action: "Open Screening" },
  { combo: "Ctrl+A", action: "Open Crew" },
  { combo: "Ctrl+B", action: "Open Protocol bus" },
  { combo: "Ctrl+,", action: "Open Settings" },
  { combo: "Ctrl+?", action: "Show shortcut sheet" },
  { combo: "Ctrl+G", action: "Reopen guided tour" },
  { combo: "Ctrl+F", action: "Focus search input on page" },
  { combo: "Ctrl+R", action: "Load this page again" },
  { combo: "Space", action: "Pause or resume live messages on the Protocol bus page" },
];

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  return (
    target.isContentEditable ||
    ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) ||
    target.closest('[contenteditable="true"]') !== null
  );
}

/** Where Ctrl and a letter lead. */
const PAGES: Record<string, string> = {
  n: "/productions",
  d: "/",
  m: "/screening",
  a: "/agents",
  b: "/protocol-bus",
  ",": "/settings",
};

/** What else Ctrl and a letter do. */
const ACTIONS: Record<string, () => void> = {
  f: () =>
    document
      .querySelector<HTMLInputElement>(
        'input[type="search"], input[placeholder*="Search"], input[placeholder*="search"]',
      )
      ?.focus(),
  r: () => window.location.reload(),
  g: () => document.dispatchEvent(new Event("guided-tour-open")),
};

/** Space presses the button, link or fold that has the focus, so it is only free elsewhere. */
function usesSpace(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && target.matches('button, a, summary, video, [role="button"], [tabindex="0"]');
}

export function KeyboardShortcuts() {
  const router = useRouter();
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const dialogTitleId = useId();
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const closeButtonRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    /** What this key does here, or undefined when it is not ours. */
    function actionOf(event: KeyboardEvent): (() => void) | undefined {
      const key = event.key.toLowerCase();
      if (key === "escape") {
        return open ? () => setOpen(false) : undefined;
      }
      if (isEditableTarget(event.target)) {
        return undefined;
      }
      if (!event.ctrlKey && !event.metaKey) {
        return key === " " && pathname === "/protocol-bus" && !usesSpace(event.target)
          ? () => window.dispatchEvent(new CustomEvent("protocol-bus-toggle-live"))
          : undefined;
      }
      if (key === "?") {
        return () => setOpen((current) => !current);
      }
      const page = PAGES[key];
      return page ? () => router.push(page) : ACTIONS[key];
    }

    function onKeyDown(event: KeyboardEvent) {
      const action = actionOf(event);
      if (action) {
        event.preventDefault();
        action();
      }
    }

    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [open, pathname, router]);

  useDialogFocus(open, dialogRef, closeButtonRef);

  if (!open) {
    return null;
  }

  return (
    <div
      className="shortcut-sheet-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby={dialogTitleId}
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          setOpen(false);
        }
      }}
    >
      <div ref={dialogRef} className="shortcut-sheet">
        <div className="panel-title-row">
          <h2 id={dialogTitleId}>Keyboard shortcuts</h2>
          <button
            ref={closeButtonRef}
            type="button"
            className="secondary-button"
            onClick={() => setOpen(false)}
          >
            Close
          </button>
        </div>
        <ul className="summary-list">
          {SHORTCUTS.map((entry) => (
            <li key={entry.combo}>
              <strong>{entry.combo}</strong>
              <span>{entry.action}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { getOperationsAgents, listStudioProductions, type StudioProductionEntry } from "../lib/api-client";
import { formatDateTime } from "../lib/format";
import { NAV_GROUPS } from "../lib/navigation";
import { plainName } from "../lib/producer";
import { productionStatusLabel } from "../lib/studio";
import { useDialogFocus } from "../lib/use-dialog-focus";
import { Icon } from "./icons";

const DEBOUNCE_MS = 180;
const MAX_RESULTS_PER_GROUP = 5;

/** Keyboard shortcuts shown next to nav items. */
const NAV_SHORTCUTS: Record<string, string> = {
  "/": "Ctrl+D",
  "/productions": "Ctrl+N",
  "/agents": "Ctrl+A",
  "/protocol-bus": "Ctrl+B",
  "/settings": "Ctrl+,",
};

/** Icons for nav groups. */
const GROUP_ICONS: Record<string, string> = {
  Studio: "⟳",
  Monitor: "◉",
  System: "⚙",
};

type PaletteItem = {
  id: string;
  group: string;
  label: string;
  sublabel?: string;
  shortcut?: string;
  icon?: string;
  href?: string;
  onSelect?: () => void;
};

/**
 * 6C — Command Palette.
 *
 * - Empty query → navigation links + quick actions.
 * - Query ≥ 2 chars → search productions (on the server) and crew.
 * - Ctrl+K or custom event "command-palette-open" opens the palette.
 * - Full ARIA listbox pattern; keyboard navigable.
 */
export function CommandPalette() {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);

  // What the search found, and the crew, loaded once
  const [found, setFound] = useState<{ words: string; productions: StudioProductionEntry[] }>({
    words: "",
    productions: [],
  });
  const [agents, setAgents] = useState<Array<{ agent_id: string; name: string; state: string; pod: string }>>([]);

  const inputRef = useRef<HTMLInputElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const hasLoadedRef = useRef(false);

  // Lazy-load palette data the first time the palette opens.
  useEffect(() => {
    if (!open || hasLoadedRef.current) {
      return;
    }
    hasLoadedRef.current = true;
    void getOperationsAgents()
      .then((snap) =>
        setAgents(
          snap.agents.map((a) => ({
            agent_id: a.agent_id,
            name: a.name,
            state: a.state,
            pod: a.pod,
          })),
        ),
      )
      .catch(() => {});
  }, [open]);

  // Debounce query.
  useEffect(() => {
    // The results change with the debounced query, so the highlight goes back
    // to the first item at the same moment.
    const id = window.setTimeout(() => {
      setDebouncedQuery(query);
      setActiveIndex(0);
    }, DEBOUNCE_MS);
    return () => window.clearTimeout(id);
  }, [query]);

  // The studio may hold more productions than one list, so the server searches them.
  useEffect(() => {
    const words = debouncedQuery.trim();
    if (words.length < 2) return undefined;
    let wanted = true;
    void listStudioProductions({ query: words, limit: MAX_RESULTS_PER_GROUP })
      .then((page) => wanted && setFound({ words, productions: page.productions }))
      .catch(() => {});
    return () => {
      wanted = false;
    };
  }, [debouncedQuery]);

  // Global Ctrl+K + custom event listener.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key === "k") {
        e.preventDefault();
        setOpen(true);
      }
      if (e.key === "Escape" && open) {
        close();
      }
    }
    function onCustom() {
      setOpen(true);
    }
    document.addEventListener("keydown", onKey);
    document.addEventListener("command-palette-open", onCustom);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("command-palette-open", onCustom);
    };
  }, [open]);

  useDialogFocus(open, dialogRef, inputRef);

  // The list is longer than the box: what the arrow keys choose has to be in sight.
  useEffect(() => {
    dialogRef.current?.querySelector('[role="option"][aria-selected="true"]')?.scrollIntoView?.({ block: "nearest" });
  }, [activeIndex, open]);

  function close() {
    setOpen(false);
    setQuery("");
    setDebouncedQuery("");
    setActiveIndex(0);
  }

  // ── Build item list ──────────────────────────────────────────────────────

  const isSearching = debouncedQuery.trim().length >= 2;

  const navItems: PaletteItem[] = useMemo(
    () =>
      NAV_GROUPS.flatMap((group) =>
        group.items.map((item) => ({
          id: `nav-${item.href}`,
          group: group.label,
          label: item.label,
          sublabel: item.description,
          shortcut: NAV_SHORTCUTS[item.href],
          icon: GROUP_ICONS[group.label] ?? "→",
          href: item.href,
        })),
      ),
    [],
  );

  const actionItems: PaletteItem[] = useMemo(
    () => [
      {
        id: "action-shortcuts",
        group: "Actions",
        label: "Keyboard shortcuts",
        sublabel: "See all keyboard shortcuts",
        shortcut: "Ctrl+?",
        icon: "⌨",
        onSelect: () => {
          document.dispatchEvent(new KeyboardEvent("keydown", { key: "?", ctrlKey: true, bubbles: true }));
        },
      },
      {
        id: "action-refresh",
        group: "Actions",
        label: "Refresh page",
        sublabel: "Load this page again",
        shortcut: "Ctrl+R",
        icon: "↺",
        onSelect: () => window.location.reload(),
      },
    ],
    [],
  );

  const searchItems: PaletteItem[] = useMemo(() => {
    const q = debouncedQuery.trim().toLowerCase();
    if (q.length < 2) return [];

    // Pages stay searchable while typing ("settings" used to return nothing).
    const pageResults: PaletteItem[] = navItems.filter(
      (item) =>
        item.label.toLowerCase().includes(q) || String(item.sublabel ?? "").toLowerCase().includes(q),
    );

    const productions = found.words === debouncedQuery.trim() ? found.productions : [];
    const productionResults: PaletteItem[] = productions.map((p) => ({
        id: `production-${p.production_id}`,
        group: "Productions",
        label: p.title,
        sublabel: `${productionStatusLabel(p.status)} · ${formatDateTime(p.updated_at)}`,
        icon: "◎",
        href: `/productions/detail?id=${encodeURIComponent(p.production_id)}`,
      }));

    const agentResults: PaletteItem[] = agents
      .filter(
        (a) =>
          a.name.toLowerCase().includes(q) ||
          a.agent_id.toLowerCase().includes(q) ||
          a.pod.toLowerCase().includes(q),
      )
      .slice(0, MAX_RESULTS_PER_GROUP)
      .map((a) => ({
        id: `agent-${a.agent_id}`,
        group: "Crew",
        label: a.name,
        sublabel: `${plainName(a.state)} · ${plainName(a.pod)}`,
        icon: "◈",
        href: "/agents",
      }));

    return [...pageResults, ...productionResults, ...agentResults];
  }, [debouncedQuery, found, agents, navItems]);

  const allItems: PaletteItem[] = useMemo(
    () => (isSearching ? searchItems : [...navItems, ...actionItems]),
    [isSearching, searchItems, navItems, actionItems],
  );

  // Group items for rendering.
  const grouped: [string, PaletteItem[]][] = useMemo(() => {
    const map = new Map<string, PaletteItem[]>();
    for (const item of allItems) {
      const bucket = map.get(item.group) ?? [];
      bucket.push(item);
      map.set(item.group, bucket);
    }
    return Array.from(map.entries());
  }, [allItems]);

  // ── Keyboard navigation ──────────────────────────────────────────────────

  function handleKeyDown(e: React.KeyboardEvent) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIndex((i) => Math.min(i + 1, allItems.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIndex((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      const item = allItems[activeIndex];
      if (item) selectItem(item);
    } else if (e.key === "Escape") {
      close();
    }
  }

  function selectItem(item: PaletteItem) {
    if (item.href) router.push(item.href);
    else item.onSelect?.();
    close();
  }

  if (!open) return null;

  let flatIndex = -1;

  return (
    <div
      className="cmd-palette-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Command palette"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <div ref={dialogRef} className="cmd-palette">
        {/* Search input */}
        <div className="cmd-palette-input-wrap">
          <Icon name="search" />
          <input
            ref={inputRef}
            type="text"
            className="cmd-palette-input"
            placeholder={isSearching ? "Search productions and crew…" : "Type to search, or pick a page below…"}
            value={query}
            autoComplete="off"
            spellCheck={false}
            aria-label="Command palette search"
            role="combobox"
            aria-autocomplete="list"
            aria-expanded={allItems.length > 0}
            aria-controls="cmd-palette-list"
            aria-activedescendant={allItems[activeIndex] ? `cmd-item-${allItems[activeIndex].id}` : undefined}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={handleKeyDown}
          />
          {query.length > 0 && (
            <button
              type="button"
              className="cmd-palette-clear"
              aria-label="Clear search"
              onClick={() => {
                setQuery("");
                setDebouncedQuery("");
                setActiveIndex(0);
                inputRef.current?.focus();
              }}
            >
              ✕
            </button>
          )}
        </div>

        {/* Results list */}
        <div
          id="cmd-palette-list"
          role="listbox"
          aria-label="Results"
          className="cmd-palette-results"
        >
          {grouped.map(([group, items]) => (
            <div key={group} className="cmd-section" role="group" aria-label={group}>
              <span className="cmd-section-label" aria-hidden="true">{group}</span>
              {items.map((item) => {
                flatIndex++;
                const itemIndex = flatIndex;
                const isActive = activeIndex === itemIndex;
                return (
                  <div
                    key={item.id}
                    id={`cmd-item-${item.id}`}
                    role="option"
                    aria-selected={isActive}
                    className={`cmd-item${isActive ? " active" : ""}`}
                    onClick={() => selectItem(item)}
                    onMouseEnter={() => setActiveIndex(itemIndex)}
                  >
                    {item.icon && (
                      <span className="cmd-item-icon" aria-hidden="true">
                        {item.icon}
                      </span>
                    )}
                    <span className="cmd-item-body">
                      <span className="cmd-item-label">{item.label}</span>
                      {item.sublabel && (
                        <span className="cmd-item-sublabel">{item.sublabel}</span>
                      )}
                    </span>
                    {item.shortcut && (
                      <kbd className="cmd-item-shortcut">{item.shortcut}</kbd>
                    )}
                  </div>
                );
              })}
            </div>
          ))}
        </div>
        <p role="status" className={isSearching && allItems.length === 0 ? "cmd-palette-empty" : "sr-only"}>
          {isSearching &&
            (allItems.length === 0 ? `No results for “${debouncedQuery.trim()}”` : `${allItems.length} found`)}
        </p>

        {/* Footer hint */}
        <div className="cmd-palette-footer" aria-hidden="true">
          <span>↑↓ Navigate</span>
          <span>↵ Select</span>
          <span>Esc Close</span>
        </div>
      </div>
    </div>
  );
}

/**
 * Trigger button for the shell header. Clicking opens the command palette
 * by firing the custom "command-palette-open" event.
 */
export function CommandPaletteTrigger() {
  function open() {
    document.dispatchEvent(new Event("command-palette-open"));
  }
  return (
    <button type="button" className="cmd-palette-trigger" onClick={open} title="Open command palette (Ctrl+K)">
      <Icon name="search" size={16} />
      <span className="cmd-palette-trigger-label">Search…</span>
      <kbd className="cmd-palette-trigger-badge">Ctrl+K</kbd>
    </button>
  );
}

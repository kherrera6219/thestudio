export type NavItem = {
  href: string;
  label: string;
  description: string;
};

export type NavGroup = {
  label: string;
  items: NavItem[];
};

/**
 * Grouped navigation structure. Each group renders with a muted section label
 * and a hairline divider. The flat NAV_ITEMS export is derived from this for
 * any code that still needs a flat list (e.g., active-path matching).
 */
export const NAV_GROUPS: NavGroup[] = [
  {
    label: "Studio",
    items: [
      { href: "/", label: "Home", description: "Studio overview and system health" },
      { href: "/productions", label: "Productions", description: "Producer chat, brief, shot board and cost" },
      { href: "/screening", label: "Screening", description: "Watch rendered cuts, approve or send notes" },
    ],
  },
  {
    label: "Observability",
    items: [
      { href: "/agents", label: "Agents", description: "The crew and who is working" },
      { href: "/protocol-bus", label: "Protocol Bus", description: "Live protocol stream and filters" },
      { href: "/alerts", label: "Alerts", description: "System alerts and health events" },
    ],
  },
  {
    label: "Configuration",
    items: [
      { href: "/databases", label: "Databases", description: "Database health and diagnostics" },
      { href: "/audit", label: "Audit Log", description: "Chronological system activity and event log" },
      { href: "/settings", label: "Settings", description: "Local runtime and integration controls" },
    ],
  },
];

/** Flat list derived from NAV_GROUPS — use for active-path matching and any
 *  code that iterates all nav items without needing group context. */
export const NAV_ITEMS: NavItem[] = NAV_GROUPS.flatMap((group) => group.items);

/**
 * Determine whether a navigation item should be highlighted for the given
 * pathname using longest-prefix matching across all nav items so nested routes
 * like `/missions/history` do not simultaneously highlight `/missions`.
 */
export function isNavItemActive(
  pathname: string,
  href: string,
  items: NavItem[] = NAV_ITEMS,
): boolean {
  if (href === "/") {
    return pathname === "/";
  }
  const matches = (candidateHref: string) =>
    candidateHref !== "/" &&
    (pathname === candidateHref || pathname.startsWith(`${candidateHref}/`));

  if (!matches(href)) {
    return false;
  }

  let longestMatchLength = href.length;
  for (const item of items) {
    if (matches(item.href) && item.href.length > longestMatchLength) {
      longestMatchLength = item.href.length;
    }
  }
  return href.length === longestMatchLength;
}


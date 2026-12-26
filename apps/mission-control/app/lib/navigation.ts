import type { IconName } from "../components/icons";

export type NavItem = {
  href: string;
  label: string;
  description: string;
  icon?: IconName;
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
      { href: "/", label: "Home", icon: "home", description: "Studio overview and system health" },
      { href: "/productions", label: "Productions", icon: "productions", description: "Producer chat, brief, shot board and cost" },
      { href: "/screening", label: "Screening", icon: "screening", description: "Watch rendered cuts, approve or send notes" },
    ],
  },
  {
    label: "Monitor",
    items: [
      { href: "/agents", label: "Crew", icon: "crew", description: "The crew and who is working" },
      { href: "/protocol-bus", label: "Protocol bus", icon: "bus", description: "What the crew tell each other, live" },
      { href: "/health", label: "Health", icon: "health", description: "What runs, what is wrong and what to do" },
      { href: "/alerts", label: "Alerts", icon: "alert", description: "What went wrong, and what to do about it" },
    ],
  },
  {
    label: "System",
    items: [
      { href: "/databases", label: "Databases", icon: "database", description: "What the studio stores, and whether it is healthy" },
      { href: "/audit", label: "Activity log", icon: "log", description: "What happened in the studio, newest first" },
      { href: "/settings", label: "Settings", icon: "settings", description: "Keys, models, spending, backups and finished films" },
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


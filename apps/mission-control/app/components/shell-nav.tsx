"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { Icon } from "./icons";
import { NAV_GROUPS, isNavItemActive } from "../lib/navigation";

export function ShellNav() {
  const pathname = usePathname();

  return (
    <nav aria-label="Primary" className="shell-nav">
      {NAV_GROUPS.map((group) => (
        <div key={group.label} className="shell-nav-group">
          <span className="shell-nav-group-label" aria-hidden="true">
            {group.label}
          </span>
          <ul className="shell-nav-list">
            {group.items.map((item) => {
              const active = isNavItemActive(pathname, item.href);
              return (
                <li key={item.href}>
                  <Link
                    href={item.href}
                    className={`shell-nav-item ${active ? "active" : ""}`}
                    aria-current={active ? "page" : undefined}
                    title={item.description}
                  >
                    {item.icon && <Icon name={item.icon} />}
                    <span className="shell-nav-label">{item.label}</span>
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </nav>
  );
}

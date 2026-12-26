import type { ReactNode } from "react";

/** Line icons in the style of Segoe Fluent Icons: 20px grid, 1.25px strokes, current text color. */
const PATHS = {
  home: <path d="M3.5 8.8 10 3.5l6.5 5.3v7.2a.5.5 0 0 1-.5.5h-3.5v-5h-5v5H4a.5.5 0 0 1-.5-.5Z" />,
  productions: (
    <>
      <rect x="3" y="8" width="14" height="8.5" rx="1.2" />
      <path d="m3.2 8-.6-2.5 13.2-3 .6 2.6ZM7 4.5l1.8 2.4M11.2 3.6 13 6" />
    </>
  ),
  screening: (
    <>
      <rect x="2.5" y="4" width="15" height="11" rx="1.5" />
      <path d="m8.5 7.2 4 2.3-4 2.3ZM7 17.5h6" />
    </>
  ),
  crew: (
    <>
      <circle cx="7.5" cy="7" r="2.8" />
      <path d="M2.5 16c0-2.8 2.2-4.5 5-4.5s5 1.7 5 4.5M12.8 4.6a2.6 2.6 0 0 1 0 4.8M14.6 12c1.8.6 2.9 2 2.9 4" />
    </>
  ),
  health: <path d="M10 16.5S3 12.4 3 7.6A3.6 3.6 0 0 1 10 6a3.6 3.6 0 0 1 7 1.6c0 4.8-7 8.9-7 8.9ZM5.8 9.8h2l1.3-2.3 1.8 4.4 1.2-2.1h2.1" />,
  bus: <path d="M2.5 10h3l2-5.5 4 11 2.2-5.5h3.8" />,
  alert: <path d="M10 2.8a4.8 4.8 0 0 0-4.8 4.8v3.2L3.8 14h12.4l-1.4-3.2V7.6A4.8 4.8 0 0 0 10 2.8ZM8 14.2a2 2 0 0 0 4 0" />,
  database: (
    <>
      <ellipse cx="10" cy="5" rx="6" ry="2.3" />
      <path d="M4 5v10c0 1.3 2.7 2.3 6 2.3s6-1 6-2.3V5M4 10c0 1.3 2.7 2.3 6 2.3s6-1 6-2.3" />
    </>
  ),
  log: <path d="M5 2.5h10a.8.8 0 0 1 .8.8v13.4a.8.8 0 0 1-.8.8H5a.8.8 0 0 1-.8-.8V3.3a.8.8 0 0 1 .8-.8ZM7 6.5h6M7 10h6M7 13.5h3.5" />,
  settings: (
    <>
      <path d="M3 6h7.5M14.5 6H17M3 14h2.5M9.5 14H17" />
      <circle cx="12.5" cy="6" r="2" />
      <circle cx="7.5" cy="14" r="2" />
    </>
  ),
  search: (
    <>
      <circle cx="8.8" cy="8.8" r="5.3" />
      <path d="m12.8 12.8 4 4" />
    </>
  ),
  send: <path d="m3 3.5 14 6.5-14 6.5 2-6.5Zm2 6.5h6" />,
  check: <path d="m4 10.5 4 4 8-9" />,
} satisfies Record<string, ReactNode>;

export type IconName = keyof typeof PATHS;

export function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  return (
    <svg
      className="icon"
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.25"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {PATHS[name]}
    </svg>
  );
}

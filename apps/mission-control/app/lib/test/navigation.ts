/** The address a page under test is on, and where it sent the person. */
import { vi } from "vitest";

const START = { pathname: "/", search: "" };

export const address = { ...START };
export const push = vi.fn<(href: string) => void>();

const router = { push, replace: vi.fn(), refresh: vi.fn(), back: vi.fn(), forward: vi.fn(), prefetch: vi.fn() };

export const nextNavigation = {
  useRouter: () => router,
  usePathname: () => address.pathname,
  useSearchParams: () => new URLSearchParams(address.search),
  redirect: (href: string) => {
    throw new Error(`redirect to ${href}`);
  },
};

export function resetNavigation(): void {
  Object.assign(address, START);
  push.mockReset();
}

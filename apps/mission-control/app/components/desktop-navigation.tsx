"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

/** Opens the page that the tray menu or a click on a Windows notification asked for. */
export function DesktopNavigation() {
  const router = useRouter();
  useEffect(
    () => window.electronAPI?.onNavigate?.((route) => {
      if (route.startsWith("/")) router.push(route);
    }),
    [router],
  );
  return null;
}

import type { ReactNode } from "react";
import Link from "next/link";

import { CommandPalette, CommandPaletteTrigger } from "../components/command-palette";
import { DesktopNavigation } from "../components/desktop-navigation";
import { ElectronTitlebar } from "../components/electron-titlebar";
import { GuidedTour } from "../components/guided-tour";
import { KeyboardShortcuts } from "../components/keyboard-shortcuts";
import { NotificationBell } from "../components/notification-bell";
import { ReconnectBanner } from "../components/reconnect-banner";
import { ShellBrand } from "../components/shell-brand";
import { ShellFooter } from "../components/shell-footer";
import { ShellNav } from "../components/shell-nav";

type ShellLayoutProps = {
  children: ReactNode;
};

export default function ShellLayout({ children }: ShellLayoutProps) {
  return (
    <div className="shell">
      {/* 7A — Custom frameless titlebar — renders only inside Electron (null in browser) */}
      <ElectronTitlebar />
      <DesktopNavigation />
      {/* Pre-wired for SSE/WebSocket connection state — hidden until Codex wires live transport */}
      <ReconnectBanner isVisible={false} status="retrying" />

      <aside className="shell-sidebar">
        <ShellBrand />
        <ShellNav />
      </aside>

      <div className="shell-main-column">
        <header className="shell-header">
          <div className="shell-header-search">
            <CommandPaletteTrigger />
          </div>
          <div className="shell-header-actions">
            {/* 5A — Notification bell */}
            <NotificationBell />
            <Link href="/productions" className="primary-button shell-link-button">
              New production
            </Link>
          </div>
        </header>

        <main id="main-content" className="shell-main" tabIndex={-1}>
          {children}
        </main>

        <ShellFooter />

      </div>

      {/* 6C — Command palette modal (self-contained, manages own open state) */}
      <CommandPalette />
      {/* 6B — First-visit guided tour */}
      <GuidedTour />
      <KeyboardShortcuts />
    </div>
  );
}

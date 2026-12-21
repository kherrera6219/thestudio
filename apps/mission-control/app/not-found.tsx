import Link from "next/link";

import { ShellFooter } from "./components/shell-footer";
import { ShellHeaderMeta } from "./components/shell-header-meta";
import { ShellNav } from "./components/shell-nav";

export default function NotFound() {
  return (
    <div className="shell">
      <aside className="shell-sidebar">
        <div className="shell-brand">
          <p className="eyebrow">theStudio</p>
          <h2>Studio Console</h2>
          <p className="muted">AI film studio, run from your desk</p>
        </div>
        <ShellNav />
      </aside>

      <div className="shell-main-column">
        <header className="shell-header">
          <ShellHeaderMeta />
          <div className="shell-header-actions">
            <Link href="/productions" className="primary-button shell-link-button">
              New production
            </Link>
            <Link href="/screening" className="secondary-button shell-link-button">
              Screening
            </Link>
          </div>
        </header>

        <main id="main-content" className="shell-main" tabIndex={-1} aria-labelledby="not-found-title">
          <div className="page shell-page">
            <section className="panel">
              <p className="eyebrow">Studio Console</p>
              <h1 id="not-found-title">Route not found</h1>
              <p className="muted">
                This workspace route is not available. Use the console&apos;s main pages to get back to
                your productions.
              </p>
              <div className="inline-actions">
                <Link href="/" className="primary-button shell-link-button">
                  Return Home
                </Link>
                <Link href="/productions" className="secondary-button shell-link-button">
                  View productions
                </Link>
              </div>
            </section>
          </div>
        </main>
        <ShellFooter />
      </div>
    </div>
  );
}

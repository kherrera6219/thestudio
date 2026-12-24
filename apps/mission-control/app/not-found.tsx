import Link from "next/link";

import { ShellBrand } from "./components/shell-brand";
import { ShellFooter } from "./components/shell-footer";
import { ShellNav } from "./components/shell-nav";

export default function NotFound() {
  return (
    <div className="shell">
      <aside className="shell-sidebar">
        <ShellBrand />
        <ShellNav />
      </aside>

      <div className="shell-main-column">
        <header className="shell-header">
          <div className="shell-header-actions">
            <Link href="/productions" className="primary-button shell-link-button">
              New production
            </Link>
          </div>
        </header>

        <main id="main-content" className="shell-main" tabIndex={-1} aria-labelledby="not-found-title">
          <div className="page shell-page">
            <section className="panel">
              <h1 id="not-found-title">Page not found</h1>
              <p className="muted">
                There is nothing at this address.
              </p>
              <div className="inline-actions">
                <Link href="/" className="primary-button shell-link-button">
                  Go home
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

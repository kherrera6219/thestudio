import Link from "next/link";

export default function NotFound() {
  return (
    <div className="page shell-page">
      <section className="panel">
        <h2>Page not found</h2>
        <p className="muted">There is nothing at this address.</p>
        <div className="inline-actions" style={{ marginTop: "12px" }}>
          <Link href="/" className="secondary-button shell-link-button">
            Go home
          </Link>
        </div>
      </section>
    </div>
  );
}

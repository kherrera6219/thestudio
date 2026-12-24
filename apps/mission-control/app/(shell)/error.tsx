"use client";

import { sanitizeErrorForDisplay } from "../lib/security";

type ShellErrorProps = {
  error: Error & { digest?: string };
  reset: () => void;
};

export default function ShellError({ error, reset }: ShellErrorProps) {
  const message = sanitizeErrorForDisplay(
    error.message,
    "An unexpected error occurred while rendering this page.",
  );
  return (
    <div className="page shell-page">
      <section className="panel">
        <h1>This page hit a problem</h1>
        <p className="error-box">
          {message}
        </p>
        <p className="help-text">
          Try again. If it keeps happening, check that the studio is running and export a diagnostic bundle from Settings.
        </p>
        <button type="button" onClick={reset}>
          Try again
        </button>
      </section>
    </div>
  );
}

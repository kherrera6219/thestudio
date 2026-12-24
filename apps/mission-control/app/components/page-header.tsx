import type { ReactNode } from "react";

type PageHeaderProps = {
  /** Accepts a ReactNode so callers can embed styled spans (e.g. mono-id for UUIDs). */
  title: ReactNode;
  description?: string;
  actions?: ReactNode;
};

export function PageHeader({ title, description, actions }: PageHeaderProps) {
  return (
    <div className="page-header-compact hero">
      <div className="page-header-compact-main">
        <h1>{title}</h1>
        {description && <p className="muted">{description}</p>}
      </div>
      {actions ? <div className="page-hero-actions">{actions}</div> : null}
    </div>
  );
}

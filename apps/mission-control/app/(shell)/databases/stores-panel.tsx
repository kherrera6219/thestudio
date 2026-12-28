import Link from "next/link";

import { Panel } from "../../components/panel";
import { StatusBadge, type StatusTone } from "../../components/status";
import { TechnicalName } from "../../components/technical-name";
import type { DatabaseCard } from "./stores";

const BADGES: Record<DatabaseCard["status"], { tone: StatusTone; words: string }> = {
  healthy: { tone: "healthy", words: "Healthy" },
  degraded: { tone: "critical", words: "Degraded" },
  planned: { tone: "neutral", words: "Disabled" },
};

export function StoresPanel({ cards, onRetry }: { cards: DatabaseCard[]; onRetry: () => void }) {
  return (
    <Panel title="Stores">
      <ul className="card-list">
        {cards.map((card) => (
          <li key={card.id} className={`info-card db-${card.status}`}>
            <div className="panel-title-row">
              <h3>{card.name}</h3>
              <StatusBadge tone={BADGES[card.status].tone}>{BADGES[card.status].words}</StatusBadge>
            </div>
            <TechnicalName code={card.engine} />
            <p>{card.details}</p>
            <p className="muted">Checked: {card.lastWrite}</p>
            {card.status === "degraded" && (
              <div className="db-card-actions">
                <button type="button" className="secondary-button" onClick={onRetry}>
                  Retry Connection
                </button>
              </div>
            )}
            {card.status === "planned" && (
              <div className="db-card-actions">
                <Link href="/settings" className="secondary-button shell-link-button">
                  Open Settings
                </Link>
              </div>
            )}
          </li>
        ))}
      </ul>
    </Panel>
  );
}

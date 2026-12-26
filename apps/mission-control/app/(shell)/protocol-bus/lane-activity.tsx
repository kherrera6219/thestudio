"use client";

import { useCallback, useState } from "react";

import { Panel } from "../../components/panel";
import { StatusBadge, SystemMessage } from "../../components/status";
import { TechnicalName } from "../../components/technical-name";
import { errorWords, getOperationsSummary } from "../../lib/api-client";
import { laneName } from "../../lib/names";
import { operatorRecoveryMessage } from "../../lib/operator-auth-error";
import type { ProtocolBusLaneActivitySnapshot, ProtocolBusLaneName } from "../../lib/types";
import { useLoadData } from "../../lib/use-load-data";

const LANE_ORDER: ProtocolBusLaneName[] = ["alpha", "beta", "delta", "sigma", "omega", "rho"];
export const LANES = LANE_ORDER.map((lane) => lane.toUpperCase());
const LANE_ACTIVITY_REFRESH_MS = 15_000;

/** How much each lane of the message bus carried, counted by the bus itself. */
export function LaneActivity() {
  const [laneActivity, setLaneActivity] = useState<ProtocolBusLaneActivitySnapshot | null>(null);
  const [laneActivityError, setLaneActivityError] = useState<string | null>(null);

  const loadLaneActivity = useCallback(async () => {
    try {
      const summary = await getOperationsSummary();
      setLaneActivity(summary.lane_activity);
      setLaneActivityError(null);
    } catch (loadError) {
      setLaneActivity(null);
      setLaneActivityError(
        errorWords(loadError, "Unable to load lane activity."),
      );
    }
  }, []);

  useLoadData(loadLaneActivity, { intervalMs: LANE_ACTIVITY_REFRESH_MS });

  return (
    <Panel title="Lane activity" actions={<StatusBadge tone={laneActivity ? "healthy" : "warning"}>
      {laneActivity ? "Live" : "Unavailable"}
    </StatusBadge>}>
      {laneActivityError && !laneActivity && (
        <SystemMessage tone="warning" title="Lane activity is unavailable">
          {operatorRecoveryMessage(laneActivityError)} The counts come back once the message
          bus answers again.
        </SystemMessage>
      )}
      <p className="help-text">
        Counted by the message bus itself. Dead letters are messages that could not be delivered.
      </p>
      <div className="table-wrap">
        <table className="data-table">
          <caption className="sr-only">Per-lane protocol bus activity counters.</caption>
          <thead>
            <tr>
              <th scope="col">Lane</th>
              <th scope="col">Queued</th>
              <th scope="col">Dead letters</th>
              <th scope="col">Deduplicated</th>
              <th scope="col">Replayed</th>
              <th scope="col">Dead letters waiting</th>
            </tr>
          </thead>
          <tbody>
            {LANE_ORDER.map((lane) => {
              const stats = laneActivity?.lanes[lane];
              return (
                <tr key={lane}>
                  <th scope="row">
                    {laneName(lane)} <TechnicalName code={lane.toUpperCase()} />
                  </th>
                  <td>{stats ? stats.messages_queued_total : "—"}</td>
                  <td>{stats ? stats.dlq_writes_total : "—"}</td>
                  <td>{stats ? stats.messages_deduplicated_total : "—"}</td>
                  <td>{stats ? stats.messages_replayed_total : "—"}</td>
                  <td>{stats?.dlq_depth ?? "—"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

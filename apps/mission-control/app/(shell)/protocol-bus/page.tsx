"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { OperatorAuthErrorAction } from "../../components/operator-auth-error-action";
import { PageHeader } from "../../components/page-header";
import { Panel } from "../../components/panel";
import { EmptyState, StatusBadge, SystemMessage } from "../../components/status";
import { errorWords, listOperationsEvents } from "../../lib/api-client";
import { downloadJson } from "../../lib/export";
import { laneName, serviceName } from "../../lib/names";
import { operatorRecoveryMessage } from "../../lib/operator-auth-error";
import type { BusEventRecord, LiveStateStreamEvent } from "../../lib/types";
import { useLiveStream } from "../../lib/use-live-stream";
import { useLoadData } from "../../lib/use-load-data";
import { mapEventToBusRecord, mapLiveStreamToBusRecord } from "./bus-records";
import { EventDetails } from "./event-details";
import { EventTable } from "./event-table";
import { LANES, LaneActivity } from "./lane-activity";
import { BusSparkline } from "./sparkline";

const MAX_EVENTS = 1000;

export default function ProtocolBusPage() {
  const [events, setEvents] = useState<BusEventRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [isLive, setIsLive] = useState(true);
  const [lane, setLane] = useState("ALL");
  const [query, setQuery] = useState("");
  // Synthesized heartbeats arrive every few seconds and buried mission events.
  const [showHeartbeats, setShowHeartbeats] = useState(false);
  const [selectedEvent, setSelectedEvent] = useState<BusEventRecord | null>(null);

  const loadEvents = useCallback(async () => {
    try {
      const operationEvents = await listOperationsEvents(600);
      const mapped = operationEvents
        .map((event, index) => mapEventToBusRecord(event, index))
        .sort((left, right) => new Date(right.ts).getTime() - new Date(left.ts).getTime())
        .slice(0, MAX_EVENTS);
      setEvents(mapped);
      setError(null);
    } catch (loadError) {
      const rawMessage =
        errorWords(loadError, "Unable to load protocol bus events.");
      setError(operatorRecoveryMessage(rawMessage));
      setEvents([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useLoadData(loadEvents);

  useEffect(() => {
    const toggleLive = () => setIsLive((current) => !current);
    window.addEventListener("protocol-bus-toggle-live", toggleLive);
    return () => {
      window.removeEventListener("protocol-bus-toggle-live", toggleLive);
    };
  }, []);

  const onEvent = useCallback((event: LiveStateStreamEvent) => {
    const mapped = mapLiveStreamToBusRecord(event);
    if (mapped) setEvents((current) => [mapped, ...current].slice(0, MAX_EVENTS));
    return mapped !== null;
  }, []);
  const onOpen = useCallback(() => setError(null), []);
  const stream = useLiveStream({ load: loadEvents, onEvent, onOpen, paused: !isLive });

  const filteredEvents = useMemo(() => {
    const lower = query.trim().toLowerCase();
    return events
      .filter((event) => showHeartbeats || event.message_type !== "AGENT_HEARTBEAT")
      .filter((event) => (lane === "ALL" ? true : event.protocol === lane))
      .filter((event) => {
        if (lower.length === 0) {
          return true;
        }
        return (
          event.topic.toLowerCase().includes(lower) ||
          event.summary.toLowerCase().includes(lower) ||
          event.producer.toLowerCase().includes(lower) ||
          serviceName(event.producer).toLowerCase().includes(lower) ||
          (event.subject?.toLowerCase().includes(lower) ?? false) ||
          (event.consumer?.toLowerCase().includes(lower) ?? false) ||
          (event.message_type?.toLowerCase().includes(lower) ?? false)
        );
      });
  }, [events, lane, query, showHeartbeats]);

  return (
    <div className="page shell-page">
      <PageHeader
        title="Protocol bus"
        description="The messages the crew send each other. Lane activity counts real bus messages; the table under it lists production changes."
      />

      <Panel
        title="Filters"
        actions={
          <div className="inline-actions">
            <StatusBadge tone={isLive ? (stream.transportMode === "stream" ? "healthy" : "warning") : "neutral"}>
              {isLive ? (stream.transportMode === "stream" ? "Live" : "Live, checking every 2 s") : "Paused"}
            </StatusBadge>
            <button type="button" className="secondary-button" onClick={() => setIsLive((current) => !current)}>
              {isLive ? "Pause" : "Resume"}
            </button>
            <button type="button" className="secondary-button" onClick={() => void loadEvents()}>
              Refresh
            </button>
          </div>
        }
      >
        {/* 5E — Sparkline replaces the buried msg/s plain text */}
        <BusSparkline events={events} />
        <p className="help-text">
          Live messages: {stream.eventsSeen} • Lost connections: {stream.errors} • Times asked:{" "}
          {stream.polls}
        </p>
        <div className="filters-grid">
          <label>
            Kind of message
            <select value={lane} onChange={(event) => setLane(event.target.value)}>
              <option value="ALL">All kinds</option>
              {LANES.map((name) => (
                <option key={name} value={name}>
                  {laneName(name)}
                </option>
              ))}
            </select>
          </label>
          <label>
            Search
            <input
              type="search"
              placeholder="Search by production, sender or type"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
        </div>
      </Panel>

      <LaneActivity />

      <Panel
        title="Production events"
        actions={
          <button
            type="button"
            className="secondary-button"
            disabled={filteredEvents.length === 0}
            onClick={() =>
              downloadJson(
                filteredEvents,
                `protocol-bus-${new Date().toISOString().slice(0, 10)}.json`,
              )
            }
          >
            Export JSON
          </button>
        }
      >
        <p className="help-text">
          Derived from production status changes. The kind is a label, not proof that a message
          went over the bus.
        </p>
        {loading && <p className="muted">Loading recent protocol bus events...</p>}
        {error && (
          <SystemMessage tone="critical" title="Protocol bus events are unavailable">
            {error} Live events will appear once the runtime stream or polling endpoint is available.
            <OperatorAuthErrorAction error={error} />
          </SystemMessage>
        )}
        <p className="muted">
          {filteredEvents.length} event{filteredEvents.length === 1 ? "" : "s"}
          {showHeartbeats ? "" : " (agent heartbeats hidden)"}. Scroll the table for older rows.{" "}
          <label className="inline-toggle">
            <input
              type="checkbox"
              checked={showHeartbeats}
              onChange={(event) => setShowHeartbeats(event.target.checked)}
            />{" "}
            Show agent heartbeats
          </label>
        </p>
        <EventTable events={filteredEvents} onOpen={setSelectedEvent} />
        {filteredEvents.length === 0 && (
          <EmptyState title={error ? "No stream data while runtime is offline" : "No events match the current filters"} compact>
            {error
              ? "The monitor is ready, but the event source has not returned data."
              : "Clear the search or the kind of message to broaden the visible event stream."}
          </EmptyState>
        )}
      </Panel>

      {selectedEvent && <EventDetails event={selectedEvent} onClose={() => setSelectedEvent(null)} />}
    </div>
  );
}

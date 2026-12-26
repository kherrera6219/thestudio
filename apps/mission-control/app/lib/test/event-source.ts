/** The live event stream, driven by the test. */
import { vi } from "vitest";

export class FakeEventSource {
  static last: FakeEventSource;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  close = vi.fn();
  private listeners = new Map<string, (event: { data: string }) => void>();

  constructor(readonly url: string) {
    FakeEventSource.last = this;
  }

  addEventListener(name: string, listener: (event: { data: string }) => void) {
    this.listeners.set(name, listener);
  }

  /** Send one state event; `over` fills in its fields. */
  send(over: object) {
    this.sendRaw(JSON.stringify({ stream_id: "1-0", event_type: "AGENT_UPDATE", payload: {}, ...over }));
  }

  sendRaw(data: string) {
    this.listeners.get("state_event")?.({ data });
  }
}

export function streamEvents(): void {
  vi.stubGlobal("EventSource", FakeEventSource);
}

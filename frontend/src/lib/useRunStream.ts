import { useCallback, useEffect, useRef, useState } from 'react';
import type { Run, RunEvent } from '../api/types';
import { definitions, errorMessage, runSocketUrl } from '../api/client';
import { isTerminalStatus } from './format';

export type StreamState = 'connecting' | 'live' | 'reconnecting' | 'polling' | 'off';

export interface RunStream {
  run: Run | null;
  events: RunEvent[];
  loading: boolean;
  error: string | null;
  pollError: string | null;
  stream: StreamState;
  eventsTrimmed: boolean;
  lastUpdatedAt: number | null;
  applyRun: (next: Run) => void;
  refresh: () => void;
}

const MAX_EVENTS = 500;
const POLL_MS = 1500;
const INITIAL_EVENT_WINDOW = 300;

/** Merge events by sequence, keeping ascending order and trimming old ones. */
function mergeEvents(previous: RunEvent[], incoming: RunEvent[]): RunEvent[] {
  if (incoming.length === 0) return previous;
  const bySequence = new Map<number, RunEvent>();
  for (const event of previous) bySequence.set(Number(event.sequence), event);
  for (const event of incoming) {
    const sequence = Number(event.sequence);
    if (Number.isFinite(sequence)) bySequence.set(sequence, event);
  }
  const merged = Array.from(bySequence.values()).sort((a, b) => Number(a.sequence) - Number(b.sequence));
  return merged.length > MAX_EVENTS ? merged.slice(merged.length - MAX_EVENTS) : merged;
}

function maxSequence(events: RunEvent[], floor = 0): number {
  let max = floor;
  for (const event of events) {
    const sequence = Number(event.sequence);
    if (Number.isFinite(sequence) && sequence > max) max = sequence;
  }
  return max;
}

/** Event types after which the REST snapshot should be pulled immediately. */
const SNAPSHOT_EVENT = /^(run\.(started|completed|failed|cancelled|paused|resumed|retried)|approval\.|input\.(requested|submitted)|artifact\.created)/;

/**
 * Run detail live stream:
 *  - initial REST snapshot + recent event window,
 *  - WebSocket `/api/v1/ws/runs/{id}?last_sequence=N` with exponential-backoff reconnects
 *    and REST snapshot catch-up on each reconnect,
 *  - REST snapshot polling every 1.5s while the run is active as a fallback,
 *  - event polling while the socket is not open.
 */
export function useRunStream(id: string | undefined): RunStream {
  const [run, setRunState] = useState<Run | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [eventsTrimmed, setEventsTrimmed] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [pollError, setPollError] = useState<string | null>(null);
  const [stream, setStream] = useState<StreamState>('off');
  const [lastUpdatedAt, setLastUpdatedAt] = useState<number | null>(null);

  const runRef = useRef<Run | null>(null);
  /** Highest event sequence we actually hold. Never advanced by snapshots. */
  const eventSeqRef = useRef(0);
  const refreshRef = useRef<() => void>(() => undefined);
  const aliveRef = useRef(true);

  const applyRun = useCallback((next: Run) => {
    runRef.current = next;
    setRunState(next);
    setLastUpdatedAt(Date.now());
  }, []);

  // Reset state as soon as the id changes (before the new stream effect runs).
  useEffect(() => {
    aliveRef.current = true;
    runRef.current = null;
    eventSeqRef.current = 0;
    setRunState(null);
    setEvents([]);
    setEventsTrimmed(false);
    setLoading(true);
    setError(null);
    setPollError(null);
    setStream('off');
    setLastUpdatedAt(null);
    return () => {
      aliveRef.current = false;
    };
  }, [id]);

  useEffect(() => {
    if (!id) return;
    let disposed = false;
    let socket: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let reconnectAttempt = 0;
    let hasLoaded = false;
    const isAlive = () => !disposed && aliveRef.current;

    const pushEvents = (incoming: RunEvent[]) => {
      const nextMax = maxSequence(incoming, eventSeqRef.current);
      if (nextMax > eventSeqRef.current) eventSeqRef.current = nextMax;
      setEvents((previous) => {
        const merged = mergeEvents(previous, incoming);
        if (merged.length > MAX_EVENTS || previous.length > MAX_EVENTS) setEventsTrimmed(true);
        return merged;
      });
    };

    async function fetchSnapshot(initial: boolean): Promise<Run | null> {
      try {
        const snapshot = await definitions.runSnapshot(id as string);
        if (!isAlive()) return null;
        runRef.current = snapshot;
        setRunState(snapshot);
        setLastUpdatedAt(Date.now());
        setPollError(null);
        if (initial || !hasLoaded) {
          hasLoaded = true;
          setLoading(false);
          setError(null);
        }
        return snapshot;
      } catch (err) {
        if (!isAlive()) return null;
        const message = errorMessage(err);
        if (!runRef.current) {
          setLoading(false);
          setError(message);
        } else {
          setPollError(message);
        }
        return null;
      }
    }

    async function fetchEvents(after: number): Promise<void> {
      try {
        const page = await definitions.runEvents(id as string, { after_sequence: after, limit: 300 });
        if (!isAlive()) return;
        pushEvents(page.items ?? []);
      } catch {
        /* event polling is best effort; snapshot polling still keeps the run current */
      }
    }

    function scheduleReconnect(): void {
      if (!isAlive() || reconnectTimer !== null) return;
      const current = runRef.current;
      if (current && isTerminalStatus(current.status)) {
        setStream('off');
        return;
      }
      reconnectAttempt += 1;
      setStream('reconnecting');
      const delay = Math.min(10000, 800 * 2 ** Math.min(reconnectAttempt - 1, 4)) + Math.floor(Math.random() * 250);
      reconnectTimer = window.setTimeout(async () => {
        reconnectTimer = null;
        if (!isAlive()) return;
        // Catch up on anything missed while the socket was down, then re-open with
        // the last event sequence we actually received.
        const snapshot = await fetchSnapshot(false);
        if (!isAlive()) return;
        if (snapshot && isTerminalStatus(snapshot.status)) {
          setStream('off');
          return;
        }
        connect();
      }, delay);
    }

    function connect(): void {
      if (!isAlive()) return;
      const current = runRef.current;
      if (current && isTerminalStatus(current.status)) {
        setStream('off');
        return;
      }
      if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) return;
      setStream(reconnectAttempt > 0 ? 'reconnecting' : 'connecting');
      let ws: WebSocket;
      try {
        ws = new WebSocket(runSocketUrl(id as string, eventSeqRef.current));
      } catch {
        scheduleReconnect();
        return;
      }
      socket = ws;

      ws.onopen = () => {
        if (!isAlive()) {
          ws.close();
          return;
        }
        reconnectAttempt = 0;
        setStream('live');
        setLastUpdatedAt(Date.now());
      };

      ws.onmessage = (message) => {
        if (!isAlive()) return;
        let frame: { type?: string; data?: unknown; error?: { message?: string }; ts?: string };
        try {
          frame = JSON.parse(String(message.data)) as typeof frame;
        } catch {
          return;
        }
        if (frame.type === 'snapshot' && frame.data) {
          const snapshot = frame.data as Run;
          runRef.current = snapshot;
          setRunState(snapshot);
          setLastUpdatedAt(Date.now());
          setPollError(null);
          if (isTerminalStatus(snapshot.status)) {
            try {
              ws.close();
            } catch {
              /* ignore */
            }
          }
        } else if (frame.type === 'event' && frame.data) {
          const event = frame.data as RunEvent;
          pushEvents([event]);
          if (SNAPSHOT_EVENT.test(String(event.event_type ?? ''))) void fetchSnapshot(false);
        } else if (frame.type === 'heartbeat') {
          setLastUpdatedAt(Date.now());
        } else if (frame.type === 'error') {
          setPollError(frame.error?.message || 'The live stream reported an error.');
        }
      };

      ws.onclose = () => {
        if (socket === ws) socket = null;
        if (!isAlive()) return;
        const currentRun = runRef.current;
        if (currentRun && isTerminalStatus(currentRun.status)) {
          setStream('off');
          return;
        }
        scheduleReconnect();
      };

      ws.onerror = () => {
        // A close event follows in every browser; schedule a reconnect defensively in
        // case this socket implementation only fires error.
        try {
          ws.close();
        } catch {
          /* ignore */
        }
      };
    }

    async function initialise(): Promise<void> {
      setLoading(true);
      setError(null);
      const snapshot = await fetchSnapshot(true);
      if (!isAlive() || !snapshot) return;
      const latest = Number(snapshot.last_sequence ?? 0);
      const startAfter = Number.isFinite(latest) && latest > INITIAL_EVENT_WINDOW ? latest - INITIAL_EVENT_WINDOW : 0;
      await fetchEvents(startAfter);
      if (!isAlive()) return;
      if (isTerminalStatus(snapshot.status)) {
        setStream('off');
        return;
      }
      connect();
    }

    refreshRef.current = () => {
      if (!isAlive()) return;
      if (!runRef.current) {
        void initialise();
      } else {
        void fetchSnapshot(false);
      }
    };

    void initialise();

    // Snapshot polling fallback while the run may still be active. This also
    // retries an initial load that failed while the page is open.
    const pollTimer = window.setInterval(async () => {
      if (!isAlive()) return;
      const current = runRef.current;
      if (current && isTerminalStatus(current.status)) return;
      const snapshot = await fetchSnapshot(false);
      if (!isAlive() || !snapshot) return;
      if (isTerminalStatus(snapshot.status)) {
        setStream('off');
        try {
          socket?.close();
        } catch {
          /* ignore */
        }
        // Make sure the final events (completion etc.) are present even if a
        // poll won the race against the socket.
        await fetchEvents(eventSeqRef.current);
        return;
      }
      if (!socket || socket.readyState !== WebSocket.OPEN) {
        setStream((previous) => (previous === 'off' ? 'polling' : previous === 'live' ? 'live' : previous === 'reconnecting' ? 'reconnecting' : 'polling'));
        await fetchEvents(eventSeqRef.current);
        // If the socket never came up (or was closed), try to reopen. Reconnect
        // scheduling normally handles this; this is a belt-and-braces fallback.
        if (!socket && !reconnectTimer) connect();
      }
    }, POLL_MS);

    return () => {
      disposed = true;
      window.clearInterval(pollTimer);
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      if (socket) {
        socket.onopen = null;
        socket.onmessage = null;
        socket.onclose = null;
        socket.onerror = null;
        try {
          socket.close();
        } catch {
          /* ignore */
        }
      }
    };
  }, [id]);

  const refresh = useCallback(() => {
    refreshRef.current();
  }, []);

  return {
    run,
    events,
    loading,
    error,
    pollError,
    stream,
    eventsTrimmed,
    lastUpdatedAt,
    applyRun,
    refresh,
  };
}

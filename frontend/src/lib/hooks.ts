import { useCallback, useEffect, useRef, useState } from 'react';
import { api, errorMessage } from '../api/client';

export interface UseApiResult<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
  reload: () => void;
  setData: (data: T | null) => void;
}

/**
 * Small GET hook: aborts stale requests, keeps existing data during background
 * refreshes, and optionally polls. Pass `null` to disable.
 */
export function useApi<T>(path: string | null, options: { refreshMs?: number } = {}): UseApiResult<T> {
  const { refreshMs } = options;
  const [state, setState] = useState<{ data: T | null; error: string | null; loading: boolean }>({
    data: null,
    error: null,
    loading: Boolean(path),
  });
  const [nonce, setNonce] = useState(0);
  const lastPath = useRef<string | null>(null);

  useEffect(() => {
    if (lastPath.current === path) return;
    lastPath.current = path;
    setState({ data: null, error: null, loading: Boolean(path) });
  }, [path]);

  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    let cancelled = false;
    api
      .get<T>(path, controller.signal)
      .then((data) => {
        if (!cancelled) setState({ data, error: null, loading: false });
      })
      .catch((err: unknown) => {
        if (cancelled || (err as { name?: string })?.name === 'AbortError') return;
        setState((prev) => ({ data: prev.data, error: errorMessage(err), loading: false }));
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [path, nonce]);

  useEffect(() => {
    if (!path || !refreshMs) return;
    const timer = window.setInterval(() => setNonce((n) => n + 1), refreshMs);
    return () => window.clearInterval(timer);
  }, [path, refreshMs]);

  const reload = useCallback(() => setNonce((n) => n + 1), []);
  const setData = useCallback((data: T | null) => {
    setState((prev) => ({ ...prev, data, loading: false, error: null }));
  }, []);

  return { data: state.data, error: state.error, loading: state.loading, reload, setData };
}

export function useDebounced<T>(value: T, delay = 250): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), delay);
    return () => window.clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

/** Re-renders on an interval; used for live elapsed timers. */
export function useNow(intervalMs = 1000, enabled = true): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!enabled) return;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(timer);
  }, [intervalMs, enabled]);
  return now;
}

export function useDocumentTitle(title: string | undefined): void {
  useEffect(() => {
    document.title = title ? `${title} · Crewvane` : 'Crewvane — Virtual Team OS';
  }, [title]);
}

export function useLocalStorageState<T>(key: string, initial: T | (() => T)): [T, (value: T | ((prev: T) => T)) => void] {
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = window.localStorage.getItem(key);
      if (raw !== null) return JSON.parse(raw) as T;
    } catch {
      /* ignore malformed saved state */
    }
    return typeof initial === 'function' ? (initial as () => T)() : initial;
  });
  const set = useCallback(
    (next: T | ((prev: T) => T)) => {
      setValue((prev) => {
        const resolved = typeof next === 'function' ? (next as (p: T) => T)(prev) : next;
        try {
          window.localStorage.setItem(key, JSON.stringify(resolved));
        } catch {
          /* storage may be unavailable */
        }
        return resolved;
      });
    },
    [key],
  );
  return [value, set];
}

/** Locks body scroll while `locked` is true. */
export function useBodyScrollLock(locked: boolean): void {
  useEffect(() => {
    if (!locked) return;
    const previous = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = previous;
    };
  }, [locked]);
}

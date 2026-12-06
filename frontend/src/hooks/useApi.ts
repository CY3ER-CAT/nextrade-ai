import { useCallback, useEffect, useRef, useState } from "react";

interface UseApiOptions {
  interval?: number;
  enabled?: boolean;
}

interface UseApiResult<T> {
  data: T | null;
  loading: boolean;
  refreshing: boolean;
  error: string | null;
  refresh: () => Promise<void>;
  setData: (value: T | null) => void;
}

/**
 * Runs an async loader on mount and whenever `deps` change. An optional
 * interval re-runs the loader in the background without resetting the view.
 */
export function useApi<T>(
  loader: (signal: AbortSignal) => Promise<T>,
  deps: unknown[] = [],
  options: UseApiOptions = {},
): UseApiResult<T> {
  const { interval, enabled = true } = options;
  const loaderRef = useRef(loader);
  loaderRef.current = loader;
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(enabled);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const counter = useRef(0);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const run = useCallback(async (background = false) => {
    const id = ++counter.current;
    const controller = new AbortController();
    if (background) {
      setRefreshing(true);
    } else {
      setLoading(true);
    }
    try {
      const result = await loaderRef.current(controller.signal);
      if (mounted.current && id === counter.current) {
        setData(result);
        setError(null);
      }
    } catch (cause) {
      if (controller.signal.aborted) return;
      if (mounted.current && id === counter.current) {
        setError(cause instanceof Error ? cause.message : "Request failed");
      }
    } finally {
      if (mounted.current && id === counter.current) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, []);

  useEffect(() => {
    if (!enabled) {
      setLoading(false);
      return;
    }
    void run(false);
    if (interval && interval > 0) {
      const handle = window.setInterval(() => {
        if (document.visibilityState === "visible") void run(true);
      }, interval);
      return () => window.clearInterval(handle);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, interval, run, ...deps]);

  return {
    data,
    loading,
    refreshing,
    error,
    refresh: () => run(true),
    setData,
  };
}

/**
 * Debounces a changing value so search inputs do not hammer the API.
 */
export function useDebounced<T>(value: T, delay = 350): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const handle = window.setTimeout(() => setDebounced(value), delay);
    return () => window.clearTimeout(handle);
  }, [value, delay]);
  return debounced;
}

/**
 * Tracks elapsed seconds while `active` is true. Used for long DEEP analyses.
 */
export function useElapsed(active: boolean): number {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    if (!active) {
      setSeconds(0);
      return;
    }
    const started = Date.now();
    const handle = window.setInterval(() => setSeconds(Math.round((Date.now() - started) / 1000)), 500);
    return () => window.clearInterval(handle);
  }, [active]);
  return seconds;
}

import { useEffect, useState } from "react";

export interface ApiState<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
}

interface Settled<T> {
  path: string;
  data: T | null;
  error: string | null;
}

// Fetch JSON from the API whenever `path` changes. Passing null skips the request.
// Each result is tagged with the path it answers, and only a result for the *current* path is
// returned, so a market or interval change never shows the previous chart while loading.
// `keepPrevious` opts into showing the last result while the next one loads (used by the
// market list so typing in the search box does not flash). An AbortController cancels the old
// request when the path changes, so a slow old response cannot overwrite a newer one.
export function useApi<T>(path: string | null, keepPrevious = false): ApiState<T> {
  const [settled, setSettled] = useState<Settled<T> | null>(null);

  useEffect(() => {
    if (path === null) return;
    const ctrl = new AbortController();
    fetch(path, { signal: ctrl.signal })
      .then(async (r) => {
        if (!r.ok) throw new Error(r.status === 404 ? "Not found" : `Request failed (${r.status})`);
        return (await r.json()) as T;
      })
      .then((data) => setSettled({ path, data, error: null }))
      .catch((e: Error) => {
        if (e.name !== "AbortError") setSettled({ path, data: null, error: e.message });
      });
    return () => ctrl.abort();
  }, [path]);

  if (path === null) return { data: null, error: null, loading: false };
  if (settled && settled.path === path) return { data: settled.data, error: settled.error, loading: false };
  return { data: keepPrevious && settled ? settled.data : null, error: null, loading: true };
}

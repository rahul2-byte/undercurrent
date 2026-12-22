// Fetch JSON from the API: once, or again and again with `every`. Passing null skips the request.
import { useEffect, useState } from "react";
import { DEMO, NOT_FOUND, request } from "./demo";

export interface ApiState<T> {
  data: T | null;
  /** set while the newest request for this path failed */
  error: string | null;
  loading: boolean;
  /** the data shown answers an earlier path (filters just changed) */
  stale: boolean;
}

interface Options {
  /** poll this often, in milliseconds */
  every?: number;
  /** show the last result while the next path loads */
  keepPrevious?: boolean;
}

// Each result is tagged with the path it answers, so a market or interval change never shows the
// previous chart while loading (unless `keepPrevious`, used where a flash would be worse). A path
// change aborts the old request, so a slow old response cannot overwrite a newer one. Polling sends
// one request at a time, pauses while the tab is hidden, asks again when it is visible, keeps the
// last good data through a failure and always shows the last result while the next one loads.
export function useApi<T>(path: string | null, { every, keepPrevious = every !== undefined }: Options = {}): ApiState<T> {
  const [settled, setSettled] = useState<{ path: string; data: T | null; error: string | null } | null>(null);

  useEffect(() => {
    if (path === null) return;
    const url = path;
    let done = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let ctrl: AbortController | null = null;

    async function load() {
      clearTimeout(timer);
      ctrl?.abort();
      const mine = (ctrl = new AbortController());
      try {
        const r = await request(url, { signal: mine.signal });
        if (!r.ok) throw new Error(r.status === 404 ? NOT_FOUND : `Request failed (${r.status})`);
        const data = (await r.json()) as T;
        setSettled({ path: url, data, error: null });
      } catch (e) {
        if (mine.signal.aborted) return;
        const error = e instanceof Error ? e.message : "Request failed";
        setSettled((s) => ({ path: url, data: s?.path === url ? s.data : null, error }));
      }
      if (every && !DEMO && !done && !document.hidden && ctrl === mine) timer = setTimeout(load, every);
    }

    function onVisibility() {
      if (document.hidden) clearTimeout(timer);
      else void load();
    }

    void load();
    if (every && !DEMO) document.addEventListener("visibilitychange", onVisibility);
    return () => {
      done = true;
      clearTimeout(timer);
      ctrl?.abort();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [path, every]);

  const current = path !== null && settled?.path === path;
  const shown = path !== null && (current || keepPrevious) ? settled : null;
  return {
    data: shown?.data ?? null,
    error: current ? (settled?.error ?? null) : null,
    loading: path !== null && !current,
    stale: shown !== null && !current,
  };
}

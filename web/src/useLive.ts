import { useEffect, useState } from "react";

export interface LiveState<T> {
  data: T | null;
  /** set while the newest request failed; the last good data stays */
  error: string | null;
  /** the data shown answers an earlier path (filters just changed) */
  stale: boolean;
}

// Poll a JSON endpoint. One request at a time (the next is scheduled when the last has ended),
// nothing while the tab is hidden or `paused`, and a fresh request as soon as it is visible again.
export function useLive<T>(path: string | null, everyMs = 5000, paused = false): LiveState<T> {
  const [settled, setSettled] = useState<{ path: string; data: T | null; error: string | null } | null>(null);

  useEffect(() => {
    if (path === null) return;
    let done = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let ctrl: AbortController | null = null;

    async function load() {
      clearTimeout(timer);
      ctrl?.abort();
      const mine = (ctrl = new AbortController());
      try {
        const r = await fetch(path as string, { signal: mine.signal });
        if (!r.ok) throw new Error(r.status === 404 ? "Not found" : `Request failed (${r.status})`);
        const data = (await r.json()) as T;
        setSettled({ path: path as string, data, error: null });
      } catch (e) {
        if (mine.signal.aborted) return;
        const error = e instanceof Error ? e.message : "Request failed";
        setSettled((s) => ({ path: path as string, data: s?.path === path ? s.data : null, error }));
      }
      if (!done && !paused && !document.hidden && ctrl === mine) timer = setTimeout(load, everyMs);
    }

    function onVisibility() {
      if (document.hidden) clearTimeout(timer);
      else if (!paused) void load();
    }

    void load(); // also when paused: a filter change still has to be answered once
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      done = true;
      clearTimeout(timer);
      ctrl?.abort();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [path, everyMs, paused]);

  if (path === null || settled === null) return { data: null, error: null, stale: false };
  const current = settled.path === path;
  return { data: settled.data, error: current ? settled.error : null, stale: !current };
}

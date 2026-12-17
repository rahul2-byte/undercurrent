import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import type { MarketPage } from "../api";
import MarketTable from "../components/MarketTable";
import { fmtCount } from "../format";
import { useApi } from "../useApi";

const PAGE = 50;

// Filters live in the URL (?q=&window=&sort=&page=), so a filtered list can be bookmarked
// and the back button works.
export default function MarketsPage() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const window = params.get("window") ?? "";
  const sort = params.get("sort") ?? "volume";
  const page = Math.max(0, Number(params.get("page") ?? 0) || 0);

  // The text box updates immediately; the URL (and so the request) follows 300 ms later.
  const [draft, setDraft] = useState(q);
  useEffect(() => {
    if (draft === q) return;
    const id = setTimeout(() => update({ q: draft, page: "" }), 300);
    return () => clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draft]);

  function update(changes: Record<string, string>) {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    setParams(next, { replace: true });
  }

  const query = new URLSearchParams({ sort, limit: String(PAGE), offset: String(page * PAGE) });
  if (q) query.set("q", q);
  if (window) query.set("window", window);
  const { data, error, loading } = useApi<MarketPage>(`/api/markets?${query}`, true);

  const from = data ? data.offset + 1 : 0;
  const to = data ? data.offset + data.items.length : 0;

  return (
    <>
      <h1>Markets</h1>
      <div className="controls">
        <input
          type="search"
          placeholder="Search question or event"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          aria-label="Search markets"
        />
        <select value={window} onChange={(e) => update({ window: e.target.value, page: "" })} aria-label="Window">
          <option value="">All windows</option>
          <option value="election_2024">Election 2024</option>
          <option value="recent_2026">Recent 2026</option>
        </select>
        <select value={sort} onChange={(e) => update({ sort: e.target.value, page: "" })} aria-label="Sort">
          <option value="volume">Sort: volume</option>
          <option value="trades">Sort: trades</option>
          <option value="recent">Sort: most recent trade</option>
        </select>
        <span className="spacer" />
        <span className="muted mono">
          {data && data.total > 0 ? `${fmtCount(from)}-${fmtCount(to)} of ${fmtCount(data.total)}` : ""}
        </span>
        <button type="button" disabled={page === 0} onClick={() => update({ page: String(page - 1) })}>
          Previous
        </button>
        <button
          type="button"
          disabled={!data || to >= data.total}
          onClick={() => update({ page: String(page + 1) })}
        >
          Next
        </button>
      </div>
      {error && <p className="state error">Could not load markets: {error}</p>}
      {!error && !data && loading && <p className="state">Loading markets…</p>}
      {data && data.items.length === 0 && <p className="state">No markets match these filters.</p>}
      {data && data.items.length > 0 && (
        <div className={loading ? "stale" : undefined}>
          <MarketTable items={data.items} />
        </div>
      )}
    </>
  );
}

import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import type { MarketPage } from "../api";
import { Calm } from "../components/Boat";
import Loading from "../components/Loading";
import MarketTable from "../components/MarketTable";
import { PageHead, Pager } from "../components/Page";
import Term from "../components/Term";
import "../market.css";
import { useApi } from "../useApi";

const PAGE = 50;

// The list of every market, with search and filters in one row. Filters live in the URL
// (?q=&window=&sort=&page=), so a filtered list can be bookmarked and the back button works.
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
  // The search box in the header changes the URL from outside; the box here then follows it.
  useEffect(() => setDraft(q), [q]);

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
  const pager = data && { page, total: data.total, offset: data.offset, count: data.items.length, onPage: (p: number) => update({ page: String(p) }) };

  return (
    <>
      <PageHead title="Markets">
        Every yes/no question in the data, biggest first. Open one to see its price history with the unusual events marked on it. Very short crypto
        markets are left out of this list (<Term k="focus">why?</Term>).
      </PageHead>
      <div className="controls list-bar">
        <input type="search" placeholder="Search question or event" value={draft} onChange={(e) => setDraft(e.target.value)} aria-label="Search markets" />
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
        {pager && <Pager {...pager} />}
      </div>
      {error && <p className="state error">Could not load markets: {error}</p>}
      {!error && !data && loading && <Loading what="markets" />}
      {data && data.items.length === 0 && <Calm title="No markets match">Try a shorter search, or choose All windows.</Calm>}
      {data && data.items.length > 0 && (
        <div className={loading ? "stale" : undefined}>
          <MarketTable items={data.items} />
          {pager && <Pager {...pager} foot />}
        </div>
      )}
    </>
  );
}

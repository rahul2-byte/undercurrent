import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import type { UnusualPage } from "../api";
import UnusualTable from "../components/UnusualTable";
import { fmtCount } from "../format";
import { useApi } from "../useApi";

const PAGE = 50;

// The feed of scored orders. Model toggle: "Unusual" ranks by Model A (an Isolation Forest, how
// atypical the order is for its market and wallet), "Pre-move" ranks by Model B (probability that
// an information move in the same direction followed within 6 hours). Filters live in the URL.
export default function UnusualPageView() {
  const [params, setParams] = useSearchParams();
  const model = params.get("model") === "b" ? "b" : "a";
  const q = params.get("q") ?? "";
  const window = params.get("window") ?? "";
  const minUsd = params.get("min_usd") ?? "100";
  const page = Math.max(0, Number(params.get("page") ?? 0) || 0);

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

  const query = new URLSearchParams({ model, min_usd: minUsd, limit: String(PAGE), offset: String(page * PAGE) });
  if (q) query.set("q", q);
  if (window) query.set("window", window);
  const { data, error, loading } = useApi<UnusualPage>(`/api/unusual-trades?${query}`, true);

  const from = data ? data.offset + 1 : 0;
  const to = data ? data.offset + data.items.length : 0;

  return (
    <>
      <h1>Unusual trades</h1>
      <p className="lede tight">
        Every taker order, scored two ways. <strong>Unusual</strong> says how atypical an order is for its market,
        its size, its execution and its wallet's history so far. <strong>Pre-move</strong> says how much it looks like
        flow that came before a price move in the same direction. Both are statistical scores: an unusual order has
        ordinary explanations far more often than not, and a move that followed is not proof of anything.
      </p>
      <div className="tabs">
        <div className="toggle" role="group" aria-label="Model">
          <button type="button" className={model === "a" ? "on" : ""} onClick={() => update({ model: "", page: "" })}>
            Unusual
          </button>
          <button type="button" className={model === "b" ? "on" : ""} onClick={() => update({ model: "b", page: "" })}>
            Pre-move
          </button>
        </div>
        <span className="muted">
          {model === "a"
            ? "Ranked by Isolation Forest percentile."
            : "Ranked by calibrated probability of a same-direction move within 6 hours."}
        </span>
      </div>
      <div className="controls">
        <input
          type="search"
          placeholder="Search question or event"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          aria-label="Search trades"
        />
        <select value={minUsd} onChange={(e) => update({ min_usd: e.target.value === "100" ? "" : e.target.value, page: "" })} aria-label="Minimum size">
          <option value="0">Any size</option>
          <option value="100">At least $100</option>
          <option value="1000">At least $1,000</option>
          <option value="10000">At least $10,000</option>
        </select>
        <select value={window} onChange={(e) => update({ window: e.target.value, page: "" })} aria-label="Window">
          <option value="">All windows</option>
          <option value="election_2024">Election 2024</option>
          <option value="recent_2026">Recent 2026</option>
        </select>
        <span className="spacer" />
        <span className="muted mono">
          {data && data.total > 0 ? `${fmtCount(from)}-${fmtCount(to)} of ${fmtCount(data.total)}` : ""}
        </span>
        <button type="button" disabled={page === 0} onClick={() => update({ page: String(page - 1) })}>
          Previous
        </button>
        <button type="button" disabled={!data || to >= data.total} onClick={() => update({ page: String(page + 1) })}>
          Next
        </button>
      </div>
      {error && <p className="state error">Could not load trades: {error}</p>}
      {!error && !data && loading && <p className="state">Loading trades…</p>}
      {data && data.items.length === 0 && (
        <p className="state">
          {data.total === 0 && !q && !window && minUsd === "0"
            ? "No scored trades yet. Run `uv run undercurrent score-trades` to create them."
            : "No trades match these filters."}
        </p>
      )}
      {data && data.items.length > 0 && (
        <div className={loading ? "stale" : undefined}>
          <UnusualTable items={data.items} showMarket />
          <p className="muted note">
            Set: scores of <span className="mono">train</span> orders are in-sample (the models were fitted on them);
            only <span className="mono">test</span> rows are an out-of-time result. Amber marks the top 1% on a score.
          </p>
        </div>
      )}
    </>
  );
}

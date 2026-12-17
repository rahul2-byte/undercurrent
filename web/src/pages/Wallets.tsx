import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import WalletTable from "../components/WalletTable";
import { fmtCount } from "../format";
import { useApi } from "../useApi";
import { PERIOD_OPTIONS, type WalletPage } from "../walletApi";
import "../wallets.css";

const PAGE = 50;
const SORTS = [
  { value: "unusual", label: "Unusual" },
  { value: "edge", label: "Edge" },
  { value: "volume", label: "Volume" },
] as const;
const HELP: Record<string, string> = {
  unusual: "Ranked by the unusual-trader score (an Isolation Forest on wallet features).",
  edge: "Ranked by edge: the shrunk 6 h markout, pulled toward the average so thin histories do not win.",
  volume: "Ranked by USD traded as a taker.",
};

// The trader feed. Filters live in the URL so a view can be shared and the back button works.
export default function WalletsPage() {
  const [params, setParams] = useSearchParams();
  const sort = SORTS.some((s) => s.value === params.get("sort")) ? params.get("sort")! : "unusual";
  const q = params.get("q") ?? "";
  const window = params.get("window") ?? "recent_2026";
  const minOrders = params.get("min_orders") ?? "5";
  const significant = params.get("significant") === "1";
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

  const query = new URLSearchParams({
    sort,
    window,
    min_orders: minOrders,
    limit: String(PAGE),
    offset: String(page * PAGE),
  });
  if (significant) query.set("significant_only", "true");
  if (q) query.set("q", q);
  const { data, error, loading } = useApi<WalletPage>(`/api/wallets?${query}`, true);
  const from = data ? data.offset + 1 : 0;
  const to = data ? data.offset + data.items.length : 0;

  return (
    <>
      <h1>Traders</h1>
      <p className="lede tight">
        Wallets scored two ways. <strong>Edge</strong> asks whether a wallet's orders were followed by the price moving
        their way over the next 6 hours (a markout), shrunk toward the average and tested against luck.{" "}
        <strong>Unusual</strong> says how atypical the wallet's overall pattern is. Both are statistics about public
        on-chain activity: a high score has ordinary explanations far more often than not, and most wallets that look
        good in one period do not stay good in the next.
      </p>
      <div className="tabs">
        <div className="toggle" role="group" aria-label="Sort">
          {SORTS.map((s) => (
            <button
              key={s.value}
              type="button"
              className={sort === s.value ? "on" : ""}
              onClick={() => update({ sort: s.value === "unusual" ? "" : s.value, page: "" })}
            >
              {s.label}
            </button>
          ))}
        </div>
        <span className="muted">{HELP[sort]}</span>
      </div>
      <div className="controls">
        <input
          type="search"
          placeholder="Address starts with 0x…"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          aria-label="Search by address prefix"
        />
        <select value={window} onChange={(e) => update({ window: e.target.value === "recent_2026" ? "" : e.target.value, page: "" })} aria-label="Period">
          {PERIOD_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
        <select value={minOrders} onChange={(e) => update({ min_orders: e.target.value === "5" ? "" : e.target.value, page: "" })} aria-label="Minimum orders">
          <option value="1">Any activity</option>
          <option value="5">At least 5 orders</option>
          <option value="30">At least 30 orders</option>
          <option value="200">At least 200 orders</option>
        </select>
        <label className="muted">
          <input type="checkbox" checked={significant} onChange={(e) => update({ significant: e.target.checked ? "1" : "", page: "" })} /> Significant only (q &lt; 0.1)
        </label>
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
      {error && <p className="state error">Could not load traders: {error}</p>}
      {!error && !data && loading && <p className="state">Loading traders…</p>}
      {data && data.items.length === 0 && (
        <p className="state">
          {data.total === 0 && !q && !significant && minOrders === "1"
            ? "No trader scores yet. Run `uv run undercurrent score-wallets` to create them."
            : "No wallets match these filters."}
        </p>
      )}
      {data && data.items.length > 0 && (
        <div className={loading ? "stale" : undefined}>
          <WalletTable items={data.items} />
          <p className="muted note">
            Edge is in logit units (log-odds): +0.10 means the price moved about 0.10 log-odds further in the wallet's
            direction after 6 hours, on average. q is the Benjamini-Hochberg adjusted p-value of a sign-flip test by
            market; only wallets with at least 30 orders in 20 markets are tested. Amber marks q below 0.1 and the top
            1% on the unusual score.
          </p>
        </div>
      )}
    </>
  );
}

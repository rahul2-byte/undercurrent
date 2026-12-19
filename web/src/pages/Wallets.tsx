import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import WalletTable from "../components/WalletTable";
import { EdgeMark } from "../components/Inline";
import { HowTo, PageHead, Pager } from "../components/Page";
import Term from "../components/Term";
import { useApi } from "../useApi";
import { PERIOD_OPTIONS, type WalletPage } from "../walletApi";

const PAGE = 50;
const SORTS = [
  { value: "edge", label: "Edge" },
  { value: "unusual", label: "Unusual" },
  { value: "volume", label: "Volume" },
] as const;
const HELP: Record<string, string> = {
  unusual: "Least typical wallets first, judged on their overall trading pattern.",
  edge: "Highest edge first. Wallets with few orders are pulled toward the average.",
  volume: "Most USD traded as a taker first.",
};

// The trader feed. It opens on edge among wallets with 30 or more orders, because the top of the
// other rankings is wallets with too few orders to test. Filters live in the URL so a view can be shared and the back button works.
export default function WalletsPage() {
  const [params, setParams] = useSearchParams();
  const sort = SORTS.some((s) => s.value === params.get("sort")) ? params.get("sort")! : "edge";
  const q = params.get("q") ?? "";
  const window = params.get("window") ?? "recent_2026";
  const minOrders = params.get("min_orders") ?? "30";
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
  return (
    <>
      <PageHead title="Traders">
        Is a wallet good, or lucky? <Term k="edge">Edge</Term> measures whether prices moved a wallet's way in the 6 hours after its orders, and a luck check
        says whether that could be chance. Most wallets cannot be told apart from luck.
      </PageHead>
      <HowTo>
        <dl>
          <dt>
            <EdgeMark value={0.5} lo={0.25} hi={0.75} scale={1} />
          </dt>
          <dd>Solid dot: the whole 95% range is on one side of zero. Right of the line means the price moved the wallet's way.</dd>
          <dt>
            <EdgeMark value={0.2} lo={-0.4} hi={0.8} scale={1} />
          </dt>
          <dd>Hollow dot: the range crosses zero, so the edge could just as well be nothing.</dd>
          <dt>Luck check (q)</dt>
          <dd>Below 0.1 is bold: unlikely to be luck. Only wallets with at least 30 orders in 20 markets are tested.</dd>
          <dt>Unit</dt>
          <dd>
            Edge is in <Term k="logit">log-odds</Term>, not dollars. The highest-edge wallets often trade very small sums.{" "}
            <Link to="/evaluation#traders">How well this works</Link>.
          </dd>
        </dl>
      </HowTo>
      <div className="tabs">
        <div className="toggle" role="group" aria-label="Sort">
          {SORTS.map((s) => (
            <button
              key={s.value}
              type="button"
              className={sort === s.value ? "on" : ""} aria-pressed={sort === s.value}
              onClick={() => update({ sort: s.value === "edge" ? "" : s.value, page: "" })}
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
        <select value={minOrders} onChange={(e) => update({ min_orders: e.target.value === "30" ? "" : e.target.value, page: "" })} aria-label="Minimum orders">
          <option value="1">Any activity</option>
          <option value="5">At least 5 orders</option>
          <option value="30">At least 30 orders</option>
          <option value="200">At least 200 orders</option>
        </select>
        <label className="check">
          <input type="checkbox" checked={significant} onChange={(e) => update({ significant: e.target.checked ? "1" : "", page: "" })} />
          Unlikely to be luck (q &lt; 0.1)
        </label>
        {data && <Pager page={page} total={data.total} offset={data.offset} count={data.items.length} onPage={(p) => update({ page: String(p) })} />}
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
            <strong>Bold</strong> marks q below 0.1 and the top 1% on the unusual score. A high score has ordinary explanations far more often than not.
          </p>
        </div>
      )}
    </>
  );
}

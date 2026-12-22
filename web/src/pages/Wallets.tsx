import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { Calm } from "../components/Boat";
import Loading from "../components/Loading";
import FindingNote from "../components/FindingNote";
import WalletTable from "../components/WalletTable";
import { EdgeMark } from "../components/Inline";
import { HowTo, PageHead, Pager } from "../components/Page";
import Term from "../components/Term";
import { useApi } from "../useApi";
import { PERIOD_OPTIONS, type WalletPage } from "../walletApi";
import "../data.css";

const PAGE = 50;
const SORTS = [
  { value: "edge_adjusted", label: "Edge after price" },
  { value: "edge", label: "Edge" },
  { value: "unusual", label: "Unusual" },
  { value: "volume", label: "Volume" },
] as const;
const HELP: Record<string, string> = {
  unusual: "Least typical wallets first, judged on their overall trading pattern.",
  edge: "Highest edge first. Wallets with few orders are pulled toward the average.",
  edge_adjusted: "Did the wallet do better than the price it paid would suggest? Each order is compared with the average order at the same buying price.",
  volume: "Most USD traded as a taker first.",
};

// The trader feed. It opens on edge after price (plain edge when that has not been computed) among
// wallets with 30 or more orders, because the top of the other rankings is wallets with too few
// orders to test. Filters live in the URL so a view can be shared and the back button works.
export default function WalletsPage() {
  const [params, setParams] = useSearchParams();
  // With no choice in the URL the API is asked for edge after price; without that file it answers
  // with plain edge and says so.
  const wanted = SORTS.some((s) => s.value === params.get("sort")) ? params.get("sort")! : "edge_adjusted";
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
  // Back, forward or a link can change the URL from outside; the box then follows it.
  useEffect(() => setDraft(q), [q]);

  function update(changes: Record<string, string>) {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    setParams(next, { replace: true });
  }

  const query = new URLSearchParams({
    sort: wanted,
    window,
    min_orders: minOrders,
    limit: String(PAGE),
    offset: String(page * PAGE),
  });
  if (significant) query.set("significant_only", "true");
  if (q) query.set("q", q);
  const { data, error, loading } = useApi<WalletPage>(`/api/wallets?${query}`, true);
  const adjusted = data?.adjusted_available ?? true;
  const sort = wanted === "edge_adjusted" && !adjusted ? "edge" : wanted;
  const pager = (foot: boolean) =>
    data && data.total > 0 && <Pager foot={foot} page={page} total={data.total} offset={data.offset} count={data.items.length} onPage={(p) => update({ page: String(p) })} />;

  return (
    <>
      <PageHead title="Traders">
        Is a wallet good, or lucky? <Term k="edge">Edge</Term> measures whether prices moved a wallet's way in the 6 hours after its orders, and a luck check
        says whether that could be chance. Most wallets cannot be told apart from luck.
        {adjusted && (
          <>
            {" "}
            <Term k="edgeAdj">Edge after price</Term> takes away what any order at the same buying price tended to get.
          </>
        )}
      </PageHead>
      <FindingNote id="traders" />
      <div className="controls filters">
        <div className="toggle" role="group" aria-label="Sort">
          {SORTS.filter((s) => adjusted || s.value !== "edge_adjusted").map((s) => (
            <button
              key={s.value}
              type="button"
              className={sort === s.value ? "on" : ""} aria-pressed={sort === s.value}
              onClick={() => update({ sort: s.value === "edge_adjusted" ? "" : s.value, page: "" })}
            >
              {s.label}
            </button>
          ))}
        </div>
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
          Unlikely to be luck{sort === "edge_adjusted" ? ", before and after price" : " (q < 0.1)"}
        </label>
      </div>
      <div className="listbar">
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
            {adjusted && (
              <>
                <dt>Edge after price</dt>
                <dd>
                  Some buying prices drift up by themselves, so a wallet can look good just by buying at them. This number takes that out. A wallet can be above
                  zero here and still have gained nothing: it then only did less badly than others at its prices.
                </dd>
              </>
            )}
            <dt>Luck check (q)</dt>
            <dd>Below 0.1 is bold: unlikely to be luck. Only wallets with at least 30 orders in 20 markets are tested.</dd>
            <dt>Unit</dt>
            <dd>
              Edge is in <Term k="logit">log-odds</Term>, not dollars. The highest-edge wallets often trade very small sums.{" "}
              <Link to="/evaluation#traders">How well this works</Link>.
            </dd>
          </dl>
        </HowTo>
        <p>{HELP[sort]}</p>
        {pager(false)}
      </div>
      <p className="key-line" hidden={data?.items.length === 0}>
        <strong>Bold</strong> marks {sort === "edge_adjusted" ? "a pass both before and after the price (q below 0.1 each)" : "q below 0.1"} and the top 1% on the unusual score. A high score has ordinary explanations far more often than not.
      </p>
      {error && <p className="state error">Could not load traders: {error}</p>}
      {!error && !data && loading && <Loading what="traders" />}
      {data &&
        data.items.length === 0 &&
        (data.total === 0 && !q && !significant && minOrders === "1" ? (
          <Calm title="No trader scores yet">
            Run <code>uv run undercurrent score-wallets</code> to create them.
          </Calm>
        ) : (
          <Calm title="No wallets match these filters">Try fewer minimum orders, another period or a shorter address.</Calm>
        ))}
      {data && data.items.length > 0 && (
        <div className={loading ? "stale" : undefined}>
          <WalletTable items={data.items} sort={data.sort} adjusted={data.adjusted_available} />
          {pager(true)}
        </div>
      )}
    </>
  );
}

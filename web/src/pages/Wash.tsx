import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import Stat from "../components/Stat";
import { fmtShare, WashMarketTable } from "../components/WashBits";
import type { ClusterPage, Rate, WashEval, WashMarketPage } from "../components/WashTypes";
import { fmtCount, fmtUsd, shorten } from "../format";
import { useApi } from "../useApi";
import "../wash.css";

const PAGE = 25;
const CLUSTER_PAGE = 15;

const pct = (r: Rate | undefined): string => (r && r.rate !== null ? `${(r.rate * 100).toFixed(0)}%` : "n/a");

// Wash-like volume: self-matched fills, pair round trips and rings, and wallets that trade
// together. "Wash-like" describes a pattern in the fills (tokens that go round and come back),
// never intent. Filters live in the URL.
export default function WashPageView() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const focus = params.get("focus") ?? "";
  const window = params.get("window") ?? "";
  const minVolume = params.get("min_volume") ?? "1000";
  const sort = params.get("sort") === "share" ? "share" : "usd";
  const page = Math.max(0, Number(params.get("page") ?? 0) || 0);
  const [cpage, setCpage] = useState(0);
  const [kind, setKind] = useState("");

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

  const query = new URLSearchParams({ min_volume: minVolume, sort, limit: String(PAGE), offset: String(page * PAGE) });
  if (q) query.set("q", q);
  if (focus) query.set("focus", focus);
  if (window) query.set("window", window);
  const markets = useApi<WashMarketPage>(`/api/wash/markets?${query}`, true);
  const cq = new URLSearchParams({ limit: String(CLUSTER_PAGE), offset: String(cpage * CLUSTER_PAGE) });
  if (kind) cq.set("kind", kind);
  const clusters = useApi<ClusterPage>(`/api/wash/clusters?${cq}`, true);
  const ev = useApi<WashEval>("/api/eval/wash");

  const md = markets.data;
  const from = md ? md.offset + 1 : 0;
  const to = md ? md.offset + md.items.length : 0;
  const all = ev.data?.real_data.by_group.all;
  const rec = ev.data?.injection.recall;

  return (
    <>
      <h1>Wash-like volume</h1>
      <p className="lede tight">
        Volume that changes nobody's position: a wallet pair that passes the same outcome token back and forth at
        about the same price, a ring of three or more wallets whose tokens go round and come back, or a wallet
        buying from itself. <strong>Wash-like</strong> describes the pattern in the fills, not anyone's intent; a
        market maker can look similar, which is why every flag must net to about zero and be most of both wallets'
        volume. Linked wallets are groups that fire same-direction orders in the same or the next block far more often than
        chance.
      </p>
      {all && (
        <div className="stats">
          <Stat label="Reported volume" value={fmtUsd(all.reported_usd)} note={`${fmtCount(all.markets)} markets`} />
          <Stat label="Wash-like" value={fmtUsd(all.wash_usd)} note={`${fmtShare(all.wash_share)} of reported`} />
          <Stat
            label="Focus markets"
            value={fmtShare(ev.data!.real_data.by_group.focus?.wash_share ?? 0)}
            note="wash-like share"
          />
          <Stat
            label="Short-horizon markets"
            value={fmtShare(ev.data!.real_data.by_group.non_focus?.wash_share ?? 0)}
            note="wash-like share"
          />
        </div>
      )}

      <div className="section-head">
        <h2>Markets</h2>
        <span className="muted">Reported volume, wash-like volume by type and what is left</span>
      </div>
      <div className="controls">
        <input type="search" placeholder="Search question or event" value={draft}
          onChange={(e) => setDraft(e.target.value)} aria-label="Search markets" />
        <select value={focus} onChange={(e) => update({ focus: e.target.value, page: "" })} aria-label="Market kind">
          <option value="">All markets</option>
          <option value="true">Focus markets</option>
          <option value="false">Short-horizon (not focus)</option>
        </select>
        <select value={window} onChange={(e) => update({ window: e.target.value, page: "" })} aria-label="Window">
          <option value="">All windows</option>
          <option value="election_2024">Election 2024</option>
          <option value="recent_2026">Recent 2026</option>
        </select>
        <select value={minVolume} onChange={(e) => update({ min_volume: e.target.value === "1000" ? "" : e.target.value, page: "" })}
          aria-label="Minimum volume">
          <option value="0">Any volume</option>
          <option value="1000">At least $1,000</option>
          <option value="10000">At least $10,000</option>
          <option value="100000">At least $100,000</option>
        </select>
        <div className="toggle" role="group" aria-label="Sort">
          <button type="button" className={sort === "usd" ? "on" : ""} onClick={() => update({ sort: "", page: "" })}>
            Wash USD
          </button>
          <button type="button" className={sort === "share" ? "on" : ""} onClick={() => update({ sort: "share", page: "" })}>
            Share
          </button>
        </div>
        <span className="spacer" />
        <span className="muted mono">{md && md.total > 0 ? `${fmtCount(from)}-${fmtCount(to)} of ${fmtCount(md.total)}` : ""}</span>
        <button type="button" disabled={page === 0} onClick={() => update({ page: String(page - 1) })}>Previous</button>
        <button type="button" disabled={!md || to >= md.total} onClick={() => update({ page: String(page + 1) })}>Next</button>
      </div>
      {markets.error && <p className="state error">Could not load markets: {markets.error}</p>}
      {!markets.error && !md && markets.loading && <p className="state">Loading markets…</p>}
      {md && !md.available && <p className="state">No wash results yet. Run `uv run undercurrent detect-wash` to create them.</p>}
      {md && md.available && md.items.length === 0 && <p className="state">No markets match these filters.</p>}
      {md && md.items.length > 0 && (
        <div className={markets.loading ? "stale" : undefined}>
          <WashMarketTable items={md.items} />
          <p className="muted note">
            Shown: {fmtCount(md.total)} markets with wash-like volume, {fmtUsd(md.totals.wash_usd)} of{" "}
            {fmtUsd(md.totals.reported_usd)} ({fmtShare(md.totals.wash_share)}). Amber marks a share of 10% or more.
            Adjusted = reported minus wash-like; each fill is counted once (self, then round trip, then ring).
          </p>
        </div>
      )}

      <div className="section-head">
        <h2>Clusters and linked groups</h2>
        <div className="toggle" role="group" aria-label="Kind">
          {[["", "All"], ["cluster", "Wash-like"], ["linked", "Linked"]].map(([k, label]) => (
            <button key={k} type="button" className={kind === k ? "on" : ""} onClick={() => { setKind(k); setCpage(0); }}>
              {label}
            </button>
          ))}
        </div>
        <span className="muted">Wash-like clusters join flagged groups that share wallets across markets</span>
        <span className="spacer" />
        <button type="button" disabled={cpage === 0} onClick={() => setCpage(cpage - 1)}>Previous</button>
        <button type="button" disabled={!clusters.data || (cpage + 1) * CLUSTER_PAGE >= clusters.data.total}
          onClick={() => setCpage(cpage + 1)}>Next</button>
      </div>
      {clusters.error && <p className="state error">Could not load clusters: {clusters.error}</p>}
      {!clusters.data && clusters.loading && <p className="state">Loading clusters…</p>}
      {clusters.data && clusters.data.items.length === 0 && <p className="state">No clusters yet.</p>}
      {clusters.data && clusters.data.items.length > 0 && (
        <div className={clusters.loading ? "stale" : undefined}>
          <table>
            <thead>
              <tr>
                <th>Kind</th>
                <th>Wallets</th>
                <th className="num">Wallets</th>
                <th className="num">Markets</th>
                <th className="num">Wash-like USD</th>
                <th className="num" title="1 - net token flow / gross token flow">Cancellation</th>
                <th className="num" title="Clusters: cancellation x in-group share. Linked: median lift (observed / expected markets)">Score</th>
              </tr>
            </thead>
            <tbody>
              {clusters.data.items.map((c) => (
                <tr key={c.id}>
                  <td className="nowrap">
                    <span className={`badge${c.kind === "cluster" ? " amber" : ""}`}>{c.kind === "cluster" ? "Wash-like" : "Linked"}</span>
                  </td>
                  <td className="mono">
                    <Link to={`/wash/clusters/${c.id}`}>{c.wallets.map(shorten).join(", ")}{c.n_wallets > c.wallets.length ? ", …" : ""}</Link>
                  </td>
                  <td className="num mono">{fmtCount(c.n_wallets)}</td>
                  <td className="num mono">{fmtCount(c.n_markets)}</td>
                  <td className="num mono">{c.volume === null ? "n/a" : fmtUsd(c.volume)}</td>
                  <td className="num mono">{c.cancellation === null ? "n/a" : c.cancellation.toFixed(2)}</td>
                  <td className="num mono">{c.score === null ? "n/a" : c.kind === "linked" ? `${c.score.toFixed(0)}x` : c.score.toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {rec && ev.data && (
        <>
          <div className="section-head">
            <h2>How well does it work</h2>
            <span className="muted">No labels exist, so the detectors are tested on planted patterns (full tables in the method doc)</span>
          </div>
          <div className="stats">
            <Stat label="Self-matched found" value={pct(rec.self_matched)} note="planted fills" />
            <Stat label="Pair round trips found" value={pct(rec.pair_round_trip)} note="includes hard cases" />
            <Stat label="Rings found" value={pct(rec.ring)} note="3 to 6 wallets" />
            <Stat label="Market-maker decoys flagged"
              value={pct(ev.data.injection.decoys_false_positive.decoy_mm_pair_inventory)} note="pair carrying inventory" />
            <Stat label="False links, shifted-timing null"
              value={ev.data.link_null.circular_shift_null.significant_per_replicate.join(" / ")}
              note={`vs ${fmtCount(ev.data.link_null.real_significant ?? 0)} found on real data`} />
          </div>
          <p className="muted note">
            Precision on real data is pending human labels: {ev.data.review_set.rows} flagged examples and controls
            are exported for review. Evaluation generated {ev.data.generated_at_ist}.
          </p>
        </>
      )}
    </>
  );
}

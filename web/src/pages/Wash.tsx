import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { Meter } from "../components/Inline";
import { HowTo, PageHead, Pager, SectionHead, TableWrap } from "../components/Page";
import Stat from "../components/Stat";
import Term from "../components/Term";
import { fmtShare, WashMarketTable } from "../components/WashBits";
import type { ClusterPage, Rate, WashEval, WashMarketPage } from "../components/WashTypes";
import { fmtCount, fmtUsd, shorten } from "../format";
import { useApi } from "../useApi";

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
  const all = ev.data?.real_data.by_group.all;
  const rec = ev.data?.injection.recall;

  return (
    <>
      <PageHead title="Wash-like volume">
        Some trades change nobody's position: the same tokens go back and forth between a few wallets. That makes a market look busier than it is. This page
        shows how much reported volume fits that pattern.
      </PageHead>
      <HowTo label="What counts as wash-like">
        <dl>
          <dt>
            <Term k="roundtrip" />
          </dt>
          <dd>Two wallets pass the same token back and forth at about the same price.</dd>
          <dt>
            <Term k="ring" />
          </dt>
          <dd>Three or more wallets whose tokens go round and come back.</dd>
          <dt>Self-matched</dt>
          <dd>A wallet buying from itself. None occur in this data.</dd>
          <dt>Linked wallets</dt>
          <dd>Groups that place same-direction orders in the same or the next block far more often than chance.</dd>
          <dt>Not intent</dt>
          <dd>A market maker can look similar. Every flag must net to about zero and be most of both wallets' volume in the market.</dd>
        </dl>
      </HowTo>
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

      <SectionHead title="Markets with the most wash-like volume" />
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
          <button type="button" className={sort === "usd" ? "on" : ""} aria-pressed={sort === "usd"} onClick={() => update({ sort: "", page: "" })}>
            By amount
          </button>
          <button type="button" className={sort === "share" ? "on" : ""} aria-pressed={sort === "share"} onClick={() => update({ sort: "share", page: "" })}>
            By share
          </button>
        </div>
        {md && <Pager page={page} total={md.total} offset={md.offset} count={md.items.length} onPage={(p) => update({ page: String(p) })} />}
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
            {fmtUsd(md.totals.reported_usd)} ({fmtShare(md.totals.wash_share)}). <strong>Bold</strong> marks a
            share of 10% or more. Each trade is counted once.
          </p>
        </div>
      )}

      <SectionHead title="Groups of wallets" note="Wash-like groups share flagged trades across markets. Linked groups only trade at the same moments.">
        <div className="toggle" role="group" aria-label="Kind">
          {[["", "All"], ["cluster", "Wash-like"], ["linked", "Linked"]].map(([k, label]) => (
            <button key={k} type="button" className={kind === k ? "on" : ""} aria-pressed={kind === k} onClick={() => { setKind(k); setCpage(0); }}>
              {label}
            </button>
          ))}
        </div>
        {clusters.data && (
          <Pager page={cpage} total={clusters.data.total} offset={cpage * CLUSTER_PAGE} count={clusters.data.items.length} onPage={setCpage} />
        )}
      </SectionHead>
      {clusters.error && <p className="state error">Could not load clusters: {clusters.error}</p>}
      {!clusters.data && clusters.loading && <p className="state">Loading clusters…</p>}
      {clusters.data && clusters.data.items.length === 0 && <p className="state">No clusters yet.</p>}
      {clusters.data && clusters.data.items.length > 0 && (
        <div className={clusters.loading ? "stale" : undefined}>
          <TableWrap label="Groups of wallets">
          <table>
            <thead>
              <tr>
                <th>Kind</th>
                <th>Group</th>
                <th className="num">Wallets</th>
                <th className="num">Markets</th>
                <th className="num">Wash-like USD</th>
                <th className="num"><Term k="cancellation" /></th>
                <th className="num" title="Clusters: cancellation x in-group share. Linked: median lift (observed / expected markets)">Score</th>
              </tr>
            </thead>
            <tbody>
              {clusters.data.items.map((c) => (
                <tr key={c.id}>
                  <td className="nowrap">
                    <span className={`kind${c.kind === "cluster" ? " kind-hatch" : ""}`}>{c.kind === "cluster" ? "Wash-like" : "Linked"}</span>
                  </td>
                  <td className="mono">
                    <Link to={`/wash/clusters/${c.id}`}>{c.wallets.map(shorten).join(", ")}{c.n_wallets > c.wallets.length ? ", …" : ""}</Link>
                  </td>
                  <td className="num">{fmtCount(c.n_wallets)}</td>
                  <td className="num">{fmtCount(c.n_markets)}</td>
                  <td className="num">{c.volume === null ? "n/a" : fmtUsd(c.volume)}</td>
                  <td className="num">{c.cancellation === null ? "n/a" : c.cancellation.toFixed(2)}</td>
                  <td className="num">{c.score === null ? "n/a" : c.kind === "linked" ? `${c.score.toFixed(0)}x` : c.score.toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          </TableWrap>
        </div>
      )}

      {rec && ev.data && (
        <>
          <SectionHead title="How well does it work?" note="Nobody publishes a list of wash trades, so the detector is tested on patterns we planted in real data." />
          <div className="stats">
            <Stat label="Planted rings found" value={pct(rec.ring)} note={<Meter share={rec.ring?.rate ?? null} width={120} />} />
            <Stat label="Planted round trips found" value={pct(rec.pair_round_trip)} note={<Meter share={rec.pair_round_trip?.rate ?? null} width={120} />} />
            <Stat
              label="Market-maker look-alikes wrongly flagged"
              value={pct(ev.data.injection.decoys_false_positive.decoy_mm_pair_inventory)}
              note={<Meter share={ev.data.injection.decoys_false_positive.decoy_mm_pair_inventory?.rate ?? null} hatched width={120} />}
            />
            <Stat
              label="Chance links when timing is shuffled"
              value={ev.data.link_null.circular_shift_null.significant_per_replicate.join(" / ")}
              note={`against ${fmtCount(ev.data.link_null.real_significant ?? 0)} links in the real data`}
            />
          </div>
          <p className="note muted">
            How often a flag on real data is right is not known: {ev.data.review_set.rows} examples are waiting for a person to label them.{" "}
            <Link to="/evaluation#wash">Full results</Link>.
          </p>
        </>
      )}
    </>
  );
}

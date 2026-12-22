// Wash-like volume (/wash): totals, the table of markets and the groups of wallets.
import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import type { WashMarketRow, ClusterPage, Rate, WashEval, WashMarketPage } from "../api";
import { Calm } from "../components/Boat";
import FindingNote from "../components/FindingNote";
import Loading from "../components/Loading";
import { Meter } from "../components/Marks";
import { TableWrap, HowTo, PageHead, Pager, SectionHead } from "../components/Page";
import Stat from "../components/Stat";
import Term from "../components/Term";
import { fmtUsd, fmtCount, shorten, WINDOW_LABELS, fmtWashShare } from "../format";
import { useApi } from "../useApi";


function breakdown(m: { self_usd: number; round_trip_usd: number; ring_usd: number }): string {
  const parts: string[] = [];
  if (m.self_usd > 0) parts.push(`self ${fmtUsd(m.self_usd)}`);
  if (m.round_trip_usd > 0) parts.push(`round trips ${fmtUsd(m.round_trip_usd)}`);
  if (m.ring_usd > 0) parts.push(`rings ${fmtUsd(m.ring_usd)}`);
  return parts.join(", ") || "none";
}

// The bar is the wash-like share of a market's volume, amber like wash-like volume everywhere. The
// share is the number that matters, so it comes right after the market; the sums are quieter. On a
// phone each market becomes a short block.
function WashMarketTable({ items }: { items: WashMarketRow[] }) {
  return (
    <TableWrap label="Markets with wash-like volume">
      <table className="d-table">
        <thead>
          <tr>
            <th>Market</th>
            <th>
              <Term k="wash">Wash-like</Term> share of volume
            </th>
            <th className="num">Wash-like</th>
            <th className="num">Reported</th>
            <th className="num">What is left</th>
            <th>By pattern</th>
          </tr>
        </thead>
        <tbody>
          {items.map((m) => (
            <tr key={m.market_id}>
              <td className="wide full">
                <Link to={`/markets/${m.market_id}`}>{m.question ?? m.market_id}</Link>
                {!m.is_focus && <span className="sub">short-horizon market</span>}
              </td>
              <td className={`nowrap lead full share-cell${m.wash_share >= 0.1 ? " hot" : ""}`}>
                <span>{fmtWashShare(m.wash_share)}</span>
                <Meter share={m.wash_share} wash width={120} />
              </td>
              <td className="num" data-label="Wash-like">
                {fmtUsd(m.wash_usd)}
              </td>
              <td className="num" data-label="Reported">
                {fmtUsd(m.reported_usd)}
              </td>
              <td className="num" data-label="What is left">
                {fmtUsd(m.adjusted_usd)}
              </td>
              <td className="quiet full">{breakdown(m)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}

const PAGE = 25;
const CLUSTER_PAGE = 15;

// A share under 1% keeps two decimals, as on the overview, so it does not read as nothing.
const windowShare = (x: number): string => (x < 0.01 ? `${(x * 100).toFixed(2)}%` : fmtWashShare(x));

// Shares of volume as labelled amber bars on one scale.
function ShareBars({ title, rows, max }: { title: string; rows: { label: string; share: number; text: string }[]; max: number }) {
  return (
    <div>
      <h2>{title}</h2>
      {rows.map((r) => (
        <div key={r.label} className="share-row">
          <span>{r.label}</span>
          <b>{r.text}</b>
          <span className="share-bar" aria-hidden="true">
            <span style={{ width: `${max > 0 ? (r.share / max) * 100 : 0}%` }} />
          </span>
        </div>
      ))}
    </div>
  );
}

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

  const query = new URLSearchParams({ min_volume: minVolume, sort, limit: String(PAGE), offset: String(page * PAGE) });
  if (q) query.set("q", q);
  if (focus) query.set("focus", focus);
  if (window) query.set("window", window);
  const markets = useApi<WashMarketPage>(`/api/wash/markets?${query}`, { keepPrevious: true });
  const cq = new URLSearchParams({ limit: String(CLUSTER_PAGE), offset: String(cpage * CLUSTER_PAGE) });
  if (kind) cq.set("kind", kind);
  const clusters = useApi<ClusterPage>(`/api/wash/clusters?${cq}`, { keepPrevious: true });
  const ev = useApi<WashEval>("/api/eval/wash");

  const md = markets.data;
  const all = ev.data?.real_data.by_group.all;
  const rec = ev.data?.injection.recall;
  const windows = Object.entries(ev.data?.real_data.wash_share_by_window ?? {}).sort(([a], [b]) => a.localeCompare(b));
  const focusShare = ev.data?.real_data.by_group.focus?.wash_share ?? 0;
  const shortShare = ev.data?.real_data.by_group.non_focus?.wash_share ?? 0;
  const maxShare = Math.max(focusShare, shortShare, ...windows.map(([, x]) => x));

  const marketsTop = useRef<HTMLDivElement>(null);
  const groupsTop = useRef<HTMLDivElement>(null);
  // The pager under a list returns to the top of the page; here each list has its own top.
  const backTo = (el: HTMLDivElement | null) => requestAnimationFrame(() => el?.scrollIntoView());
  const marketPager = (foot: boolean) =>
    md && md.total > 0 && (
      <Pager foot={foot} page={page} total={md.total} offset={md.offset} count={md.items.length}
        onPage={(p) => { update({ page: String(p) }); if (foot) backTo(marketsTop.current); }} />
    );
  const groupPager = (foot: boolean) =>
    clusters.data && clusters.data.total > 0 && (
      <Pager foot={foot} page={cpage} total={clusters.data.total} offset={cpage * CLUSTER_PAGE} count={clusters.data.items.length}
        onPage={(p) => { setCpage(p); if (foot) backTo(groupsTop.current); }} />
    );

  return (
    <>
      <PageHead title="Wash-like volume">
        Some trades change nobody's position: the same tokens go back and forth between a few wallets. That makes a market look busier than it is. This page
        shows how much reported volume fits that pattern.
      </PageHead>
      <FindingNote id="wash" line={false} numbers={false} />
      {all && (
        <div className="wash-lead">
          <div>
            <h2>Share of all reported volume</h2>
            <p className="wash-big">{fmtWashShare(all.wash_share)}</p>
            <p>
              {fmtUsd(all.wash_usd)} wash-like of {fmtUsd(all.reported_usd)} reported, in {fmtCount(all.markets)} markets.
            </p>
          </div>
          <ShareBars title="By time window" max={maxShare}
            rows={windows.map(([k, x]) => ({ label: WINDOW_LABELS[k] ?? k, share: x, text: windowShare(x) }))} />
          <ShareBars title="By kind of market" max={maxShare}
            rows={[
              { label: "Focus markets", share: focusShare, text: fmtWashShare(focusShare) },
              { label: "Short-horizon markets", share: shortShare, text: fmtWashShare(shortShare) },
            ]} />
        </div>
      )}

      <div ref={marketsTop}>
        <SectionHead title="Markets with the most wash-like volume" />
      </div>
      <div className="controls filters">
        <div className="toggle" role="group" aria-label="Sort">
          <button type="button" className={sort === "usd" ? "on" : ""} aria-pressed={sort === "usd"} onClick={() => update({ sort: "", page: "" })}>
            By amount
          </button>
          <button type="button" className={sort === "share" ? "on" : ""} aria-pressed={sort === "share"} onClick={() => update({ sort: "share", page: "" })}>
            By share
          </button>
        </div>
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
      </div>
      <div className="listbar">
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
        {marketPager(false)}
      </div>
      {md && md.items.length > 0 && (
        <p className="key-line">
          Shown: {fmtCount(md.total)} markets with wash-like volume, {fmtUsd(md.totals.wash_usd)} of{" "}
          {fmtUsd(md.totals.reported_usd)} ({fmtWashShare(md.totals.wash_share)}). <strong>Bold</strong> marks a
          share of 10% or more. Each trade is counted once.
        </p>
      )}
      {markets.error && <p className="state error">Could not load markets: {markets.error}</p>}
      {!markets.error && !md && markets.loading && <Loading what="markets" />}
      {md && !md.available && (
        <Calm title="No wash results yet">
          Run <code>uv run undercurrent detect-wash</code> to create them.
        </Calm>
      )}
      {md && md.available && md.items.length === 0 && (
        <Calm title="No markets match these filters">Try any volume, all windows or a different search.</Calm>
      )}
      {md && md.items.length > 0 && (
        <div className={markets.loading ? "stale" : undefined}>
          <WashMarketTable items={md.items} />
          {marketPager(true)}
        </div>
      )}

      <div ref={groupsTop}>
        <SectionHead title="Groups of wallets" note="Wash-like groups share flagged trades across markets. Linked groups only trade at the same moments.">
          <div className="toggle" role="group" aria-label="Kind">
            {[["", "All"], ["cluster", "Wash-like"], ["linked", "Linked"]].map(([k, label]) => (
              <button key={k} type="button" className={kind === k ? "on" : ""} aria-pressed={kind === k} onClick={() => { setKind(k); setCpage(0); }}>
                {label}
              </button>
            ))}
          </div>
          {groupPager(false)}
        </SectionHead>
      </div>
      {clusters.error && <p className="state error">Could not load clusters: {clusters.error}</p>}
      {!clusters.data && clusters.loading && <Loading what="groups of wallets" />}
      {clusters.data && clusters.data.items.length === 0 && <Calm title="No clusters yet">Choose another kind of group.</Calm>}
      {clusters.data && clusters.data.items.length > 0 && (
        <div className={clusters.loading ? "stale" : undefined}>
          <TableWrap label="Groups of wallets">
          <table className="d-table">
            <thead>
              <tr>
                <th>Kind</th>
                <th>Group</th>
                <th className="num">Wash-like USD</th>
                <th className="num">Wallets</th>
                <th className="num">Markets</th>
                <th className="num"><Term k="cancellation" /></th>
                <th className="num" title="Clusters: cancellation x in-group share. Linked: median lift (observed / expected markets)">Score</th>
              </tr>
            </thead>
            <tbody>
              {clusters.data.items.map((c) => (
                <tr key={c.id}>
                  <td className="nowrap">
                    <span className={`kind${c.kind === "cluster" ? " kind-wash" : ""}`}>{c.kind === "cluster" ? "Wash-like" : "Linked"}</span>
                  </td>
                  <td className="mono group-cell">
                    <Link to={`/wash/clusters/${c.id}`}>{c.wallets.map(shorten).join(", ")}{c.n_wallets > c.wallets.length ? ", …" : ""}</Link>
                  </td>
                  <td className="num lead" data-label="Wash-like">{c.volume === null ? "n/a" : fmtUsd(c.volume)}</td>
                  <td className="num" data-label="Wallets">{fmtCount(c.n_wallets)}</td>
                  <td className="num" data-label="Markets">{fmtCount(c.n_markets)}</td>
                  <td className="num" data-label="Cancellation">{c.cancellation === null ? "n/a" : c.cancellation.toFixed(2)}</td>
                  <td className="num" data-label="Score">{c.score === null ? "n/a" : c.kind === "linked" ? `${c.score.toFixed(0)}x` : c.score.toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          </TableWrap>
          {groupPager(true)}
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
              note={<Meter share={ev.data.injection.decoys_false_positive.decoy_mm_pair_inventory?.rate ?? null} wash width={120} />}
            />
            <Stat
              label="Chance links when timing is shuffled"
              value={ev.data.link_null.circular_shift_null.significant_per_replicate.join(" / ")}
              note={`against ${fmtCount(ev.data.link_null.real_significant ?? 0)} links in the real data`}
            />
          </div>
          <p className="note muted">
            How often a flag on real data is right has not been measured.{" "}
            <Link to="/evaluation#wash">Full results</Link>.
          </p>
        </>
      )}
    </>
  );
}

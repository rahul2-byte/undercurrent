import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import type { BarsResponse, MarketDetail, MarketMoves, MarketUnusual, Trade, TradesResponse } from "../api";
import Address from "../components/Address";
import MoveTable from "../components/MoveTable";
import PriceChart from "../components/PriceChart";
import UnusualTable from "../components/UnusualTable";
import Stat from "../components/Stat";
import { fmtShare } from "../components/WashBits";
import type { MarketWash } from "../components/WashTypes";
import { fmtCents, fmtCount, fmtStatus, fmtUsd, fmtUsdExact, fmtUtc, WINDOW_LABELS } from "../format";
import { useApi } from "../useApi";

const TRADES_PAGE = 100;

export default function MarketPage() {
  const { id } = useParams();
  const market = useApi<MarketDetail>(`/api/markets/${id}`);
  const [interval, setInterval] = useState<"5m" | "1h">("1h");
  const bars = useApi<BarsResponse>(`/api/markets/${id}/bars?interval=${interval}`);
  const moves = useApi<MarketMoves>(`/api/markets/${id}/moves`);
  const [unusualModel, setUnusualModel] = useState<"a" | "b">("a");
  const unusual = useApi<MarketUnusual>(`/api/markets/${id}/unusual-trades?model=${unusualModel}&min_usd=100&limit=25`);
  const wash = useApi<MarketWash>(`/api/markets/${id}/wash`);
  const navigate = useNavigate();

  if (market.loading) return <p className="state">Loading market…</p>;
  if (market.error || !market.data) return <p className="state error">Could not load this market: {market.error}.</p>;
  const m = market.data;

  return (
    <>
      <h1>{m.question}</h1>
      <p className="lede">
        {m.event_title}
        {" · "}
        {fmtStatus(m)}
        {m.window && ` · ${WINDOW_LABELS[m.window] ?? m.window}`}
        {!m.is_focus && " · short-horizon market (not in focus)"}
      </p>
      <div className="stats">
        <Stat label="Volume" value={fmtUsd(m.usd_volume)} />
        <Stat label="Trades" value={fmtCount(m.n_trades)} />
        <Stat label="Wallets" value={fmtCount(m.n_unique_wallets)} />
        <Stat label="Last YES price" value={fmtCents(m.last_yes_price)} />
        <Stat label="First trade (UTC)" value={fmtUtc(m.first_ts)} />
        <Stat label="Last trade (UTC)" value={fmtUtc(m.last_ts)} />
      </div>

      <WashSection wash={wash.data} />

      <div className="section-head">
        <h2>YES price and volume</h2>
        <div className="toggle" role="group" aria-label="Bar size">
          {(["5m", "1h"] as const).map((i) => (
            <button key={i} type="button" className={i === interval ? "on" : ""} onClick={() => setInterval(i)}>
              {i}
            </button>
          ))}
        </div>
        <span className="muted">Times in UTC</span>
      </div>
      {!m.is_focus && <p className="state">Price bars are only built for focus markets.</p>}
      {m.is_focus && bars.error && <p className="state error">Could not load the chart: {bars.error}</p>}
      {m.is_focus && !bars.data && bars.loading && <p className="state">Loading chart…</p>}
      {m.is_focus && bars.data && bars.data.bars.length === 0 && <p className="state">No price bars for this market.</p>}
      {m.is_focus && bars.data && bars.data.bars.length > 0 && !moves.loading && (
        <PriceChart
          bars={bars.data.bars}
          moves={moves.data?.moves ?? []}
          unusual={unusual.data?.orders ?? []}
          barSeconds={interval === "1h" ? 3600 : 300}
          onMoveClick={(moveId) => navigate(`/moves/${moveId}`)}
        />
      )}
      {m.is_focus && bars.data && bars.data.bars.length > 0 && moves.loading && <p className="state">Loading chart…</p>}
      {m.is_focus && moves.data && moves.data.moves.length > 0 && (
        <p className="legend muted">
          <span className="kind kind-information">Information</span> kept at least 30% after 6 h
          <span className="kind kind-reverted">Reverted</span> mostly gone after 6 h
          <span className="kind kind-resolution">Resolution</span> the market resolved. Arrows mark where a move
          started (up or down); click one to open it.
        </p>
      )}
      {m.is_focus && unusual.data && unusual.data.orders.length > 0 && (
        <p className="legend muted">
          <span>
            <span className="swatch" />
            Unusual order: one of this market's {unusual.data.orders.length} top-scored orders of $100 or more
            ({unusualModel === "a" ? "Unusual" : "Pre-move"} score).
          </span>
        </p>
      )}

      {m.is_focus && (
        <>
          <div className="section-head">
            <h2>Price moves</h2>
            <span className="muted">Times in UTC</span>
          </div>
          {moves.error && <p className="state error">Could not load moves: {moves.error}</p>}
          {moves.loading && <p className="state">Loading moves…</p>}
          {moves.data && moves.data.moves.length === 0 && (
            <p className="state">No price moves detected in this market.</p>
          )}
          {moves.data && moves.data.moves.length > 0 && (
            <MoveTable items={[...moves.data.moves].sort((a, b) => b.start_ts - a.start_ts)} />
          )}
        </>
      )}

      <div className="section-head">
        <h2>Unusual trades</h2>
        <div className="toggle" role="group" aria-label="Model">
          <button type="button" className={unusualModel === "a" ? "on" : ""} onClick={() => setUnusualModel("a")}>
            Unusual
          </button>
          <button type="button" className={unusualModel === "b" ? "on" : ""} onClick={() => setUnusualModel("b")}>
            Pre-move
          </button>
        </div>
        <span className="muted">Top 25 orders of $100 or more in this market. Times in UTC</span>
      </div>
      {unusual.error && <p className="state error">Could not load unusual trades: {unusual.error}</p>}
      {unusual.loading && <p className="state">Loading unusual trades…</p>}
      {unusual.data && unusual.data.orders.length === 0 && (
        <p className="state">No scored orders of $100 or more in this market.</p>
      )}
      {unusual.data && unusual.data.orders.length > 0 && <UnusualTable items={unusual.data.orders} />}

      <RecentTrades marketId={m.id} />
    </>
  );
}

// Reported vs wash-adjusted volume, with the part each detector found (each fill counted once).
function WashSection({ wash }: { wash: MarketWash | null }) {
  if (!wash || !wash.available) return null;
  const w = wash.wash_usd ?? 0;
  return (
    <>
      <div className="section-head">
        <h2>Reported vs wash-adjusted volume</h2>
        <span className="muted">
          Wash-like = fills that change nobody's position (<Link to="/wash">method on the Wash page</Link>)
        </span>
      </div>
      <div className="stats">
        <Stat label="Reported" value={fmtUsd(wash.reported_usd ?? 0)} />
        <Stat label="Wash-like" value={fmtUsd(w)} note={w > 0 ? `${fmtShare(wash.wash_share ?? 0)} of reported` : "none found"} />
        <Stat label="Adjusted" value={fmtUsd(wash.adjusted_usd ?? 0)} />
        <Stat label="Self-matched" value={fmtUsd(wash.self_usd ?? 0)} />
        <Stat label="Pair round trips" value={fmtUsd(wash.round_trip_usd ?? 0)} note={`${fmtUsd(wash.round_trip_24h_usd ?? 0)} with a 24 h window`} />
        <Stat label="Rings" value={fmtUsd(wash.ring_usd ?? 0)} />
      </div>
      {wash.top_pairs.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Top pairs</th>
              <th className="num">Matched</th>
              <th className="num">Round trips</th>
              <th className="num">Median gap</th>
              <th className="num">Cancellation</th>
              <th className="num">Share of own volume</th>
            </tr>
          </thead>
          <tbody>
            {wash.top_pairs.map((p) => (
              <tr key={p.wallet_a + p.wallet_b}>
                <td className="mono">
                  <Address value={p.wallet_a} /> · <Address value={p.wallet_b} />
                </td>
                <td className="num mono">{fmtUsd(p.matched_usd)}</td>
                <td className="num mono">{fmtCount(p.n_matches)}</td>
                <td className="num mono">{p.median_lag_s.toFixed(0)} s</td>
                <td className="num mono">{p.cancellation.toFixed(2)}</td>
                <td className="num mono">{fmtShare(p.share)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {wash.cluster_ids.length > 0 && (
        <p className="muted note">
          Clusters:{" "}
          {wash.cluster_ids.map((c) => (
            <span key={c}>
              <Link to={`/wash/clusters/${c}`} className="mono">{c}</Link>{" "}
            </span>
          ))}
        </p>
      )}
    </>
  );
}

function RecentTrades({ marketId }: { marketId: string }) {
  const [trades, setTrades] = useState<Trade[]>([]);
  const [cursor, setCursor] = useState<string | null>(null); // cursor for the page being loaded
  const [next, setNext] = useState<string | null>(null); // cursor for the page after it
  const path = `/api/markets/${marketId}/trades?limit=${TRADES_PAGE}${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`;
  const { data, error, loading } = useApi<TradesResponse>(path);

  // New market: start again from the newest trades.
  useEffect(() => {
    setTrades([]);
    setCursor(null);
    setNext(null);
  }, [marketId]);

  // A page arrived: append it and remember where the next one starts.
  useEffect(() => {
    if (!data || data.market_id !== marketId) return;
    // Dedupe by (tx, log index): `data` still holds the previous page for a moment after the
    // cursor changes, and this keeps that from being appended twice.
    setTrades((prev) => {
      const seen = new Set(prev.map((t) => `${t.transaction_hash}-${t.log_index}`));
      return [...prev, ...data.trades.filter((t) => !seen.has(`${t.transaction_hash}-${t.log_index}`))];
    });
    setNext(data.next_cursor);
  }, [data, marketId]);

  return (
    <>
      <div className="section-head">
        <h2>Recent trades</h2>
        <span className="muted">Times in UTC</span>
      </div>
      {error && <p className="state error">Could not load trades: {error}</p>}
      {trades.length === 0 && loading && <p className="state">Loading trades…</p>}
      {trades.length === 0 && !loading && !error && <p className="state">No trades.</p>}
      {trades.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Time (UTC)</th>
              <th>Side</th>
              <th>Taker action</th>
              <th className="num">Price</th>
              <th className="num">YES price</th>
              <th className="num">USD</th>
              <th>Maker</th>
              <th>Taker</th>
              <th>Tx</th>
            </tr>
          </thead>
          <tbody>
            {trades.map((t) => (
              <tr key={`${t.transaction_hash}-${t.log_index}`}>
                <td className="mono nowrap">{fmtUtc(t.timestamp, true)}</td>
                <td>{t.side}</td>
                <td>{t.taker_direction === "BUY" ? "Buys" : "Sells"}</td>
                <td className="num mono">{fmtCents(t.price)}</td>
                <td className="num mono">{fmtCents(t.yes_price)}</td>
                <td className="num mono">{fmtUsdExact(t.usd_amount)}</td>
                <td>
                  <Address value={t.maker} />
                </td>
                <td>
                  <Address value={t.taker} />
                </td>
                <td>
                  <Address value={t.transaction_hash} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {next !== null && (
        <p className="more">
          <button type="button" disabled={loading} onClick={() => setCursor(next)}>
            {loading ? "Loading…" : "Load older trades"}
          </button>
        </p>
      )}
    </>
  );
}

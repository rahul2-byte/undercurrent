import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import type { BarsResponse, MarketDetail, MarketMoves, MarketUnusual, Trade, TradesResponse } from "../api";
import Address from "../components/Address";
import { Arrow } from "../components/MoveBits";
import MoveTable from "../components/MoveTable";
import PriceChart from "../components/PriceChart";
import UnusualTable from "../components/UnusualTable";
import { Meter } from "../components/Inline";
import { PageHead, SectionHead, TableWrap } from "../components/Page";
import Stat from "../components/Stat";
import Term from "../components/Term";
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
      <p className="crumb">
        <Link to="/markets">Markets</Link>
        {m.window && ` / ${WINDOW_LABELS[m.window] ?? m.window}`}
      </p>
      <PageHead title={<span className="long">{m.question}</span>} />
      <p className="summary">{inWords(m, moves.data, wash.data)}</p>
      <div className="stats">
        <Stat label="Volume" value={fmtUsd(m.usd_volume)} />
        <Stat label="Trades" value={fmtCount(m.n_trades)} />
        <Stat label="Wallets" value={fmtCount(m.n_unique_wallets)} />
        <Stat label={<>Last <Term k="yes">YES price</Term></>} value={fmtCents(m.last_yes_price)} note={fmtStatus(m)} />
        <Stat label="Traded (UTC)" value={`${fmtUtc(m.first_ts).slice(0, 10)} to ${fmtUtc(m.last_ts).slice(0, 10)}`} small />
      </div>

      <SectionHead title="Price and volume" note="The line is the YES price; the bars below are USD traded. Times in UTC.">
        <div className="toggle" role="group" aria-label="Bar size">
          {(["5m", "1h"] as const).map((i) => (
            <button key={i} type="button" className={i === interval ? "on" : ""} aria-pressed={i === interval} onClick={() => setInterval(i)}>
              {i === "5m" ? "5 minutes" : "1 hour"}
            </button>
          ))}
        </div>
      </SectionHead>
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
      {m.is_focus && bars.data && bars.data.bars.length > 0 && (
        <p className="legend">
          {(moves.data?.moves.length ?? 0) > 0 && (
            <span>
              <Arrow direction="up" />
              <span>
                A <Term k="move">price move</Term> started. Darkest: lasting. Click an arrow to open it.
              </span>
            </span>
          )}
          {(unusual.data?.orders.length ?? 0) > 0 && (
            <span>
              <span className="swatch" style={{ margin: 0 }} /> One of the {unusual.data!.orders.length} highest-scored orders of $100 or more
            </span>
          )}
        </p>
      )}

      {m.is_focus && (
        <>
          <SectionHead title="Price moves" />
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

      <SectionHead title="Orders that stand out" note="The 25 highest-scored orders of $100 or more in this market.">
        <div className="toggle" role="group" aria-label="Score">
          <button type="button" className={unusualModel === "a" ? "on" : ""} aria-pressed={unusualModel === "a"} onClick={() => setUnusualModel("a")}>
            Unusual
          </button>
          <button type="button" className={unusualModel === "b" ? "on" : ""} aria-pressed={unusualModel === "b"} onClick={() => setUnusualModel("b")}>
            Pre-move
          </button>
        </div>
      </SectionHead>
      {unusual.error && <p className="state error">Could not load unusual trades: {unusual.error}</p>}
      {unusual.loading && <p className="state">Loading unusual trades…</p>}
      {unusual.data && unusual.data.orders.length === 0 && (
        <p className="state">No scored orders of $100 or more in this market.</p>
      )}
      {unusual.data && unusual.data.orders.length > 0 && <UnusualTable items={unusual.data.orders} />}

      <WashSection wash={wash.data} />

      <details className="more-detail">
        <summary>All trades, newest first</summary>
        <RecentTrades marketId={m.id} />
      </details>
    </>
  );
}

// The market in one or two sentences, from the same data as the sections below.
function inWords(m: MarketDetail, moves: MarketMoves | null, wash: MarketWash | null): string {
  const n = moves?.moves.length ?? 0;
  const end = m.winner ? `It resolved ${m.winner}.` : m.closed ? "It is closed." : "It was still open when the data ends.";
  const what = !moves || !m.is_focus ? "" : n === 0 ? " We found no unusual price moves." : ` We found ${fmtCount(n)} unusual price ${n === 1 ? "move" : "moves"}.`;
  const share = wash?.available ? (wash.wash_share ?? 0) : 0;
  return `${fmtCount(m.n_unique_wallets)} wallets traded ${fmtUsd(m.usd_volume)} on this question. ${end}${what}${share >= 0.01 ? ` ${fmtShare(share)} of its volume is wash-like.` : ""}`;
}

// Reported vs wash-adjusted volume, with the part each detector found (each fill counted once).
function WashSection({ wash }: { wash: MarketWash | null }) {
  if (!wash || !wash.available) return null;
  const w = wash.wash_usd ?? 0;
  if (w === 0) {
    return (
      <>
        <SectionHead title="Wash-like volume" />
        <p className="state">
          None found: no trades here fit a <Link to="/wash">wash-like pattern</Link>.
        </p>
      </>
    );
  }
  return (
    <>
      <SectionHead title="Wash-like volume" note={<>Trades that change nobody's position. <Link to="/wash">How this is found</Link>.</>} />
      <div className="stats">
        <Stat label="Wash-like share" value={fmtShare(wash.wash_share ?? 0)} note={<Meter share={wash.wash_share ?? 0} hatched width={140} />} />
        <Stat label="Reported" value={fmtUsd(wash.reported_usd ?? 0)} />
        <Stat label="Wash-like" value={fmtUsd(w)} />
        <Stat label="What is left" value={fmtUsd(wash.adjusted_usd ?? 0)} />
        <Stat label={<Term k="roundtrip">Round trips</Term>} value={fmtUsd(wash.round_trip_usd ?? 0)} note={`${fmtUsd(wash.round_trip_24h_usd ?? 0)} with a 24 h window`} />
        <Stat label={<Term k="ring">Rings</Term>} value={fmtUsd(wash.ring_usd ?? 0)} />
      </div>
      {wash.top_pairs.length > 0 && (
        <TableWrap label="Top wash-like pairs">
        <table>
          <thead>
            <tr>
              <th>Top pairs</th>
              <th className="num">Matched</th>
              <th className="num">Round trips</th>
              <th className="num">Median gap</th>
              <th className="num"><Term k="cancellation" /></th>
              <th className="num">Share of own volume</th>
            </tr>
          </thead>
          <tbody>
            {wash.top_pairs.map((p) => (
              <tr key={p.wallet_a + p.wallet_b}>
                <td className="mono">
                  <Address value={p.wallet_a} /> · <Address value={p.wallet_b} />
                </td>
                <td className="num">{fmtUsd(p.matched_usd)}</td>
                <td className="num">{fmtCount(p.n_matches)}</td>
                <td className="num">{p.median_lag_s.toFixed(0)} s</td>
                <td className="num">{p.cancellation.toFixed(2)}</td>
                <td className="num">{fmtShare(p.share)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        </TableWrap>
      )}
      {wash.cluster_ids.length > 0 && (
        <p className="muted note">
          Groups:{" "}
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
      {error && <p className="state error">Could not load trades: {error}</p>}
      {trades.length === 0 && loading && <p className="state">Loading trades…</p>}
      {trades.length === 0 && !loading && !error && <p className="state">No trades.</p>}
      {trades.length > 0 && (
        <TableWrap label="Trades">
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
                <td className="nowrap">{fmtUtc(t.timestamp, true)}</td>
                <td>{t.side}</td>
                <td>{t.taker_direction === "BUY" ? "Buys" : "Sells"}</td>
                <td className="num">{fmtCents(t.price)}</td>
                <td className="num">{fmtCents(t.yes_price)}</td>
                <td className="num">{fmtUsdExact(t.usd_amount)}</td>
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
        </TableWrap>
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

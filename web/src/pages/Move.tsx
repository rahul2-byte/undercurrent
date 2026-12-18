import { useState } from "react";
import { Link, useParams } from "react-router";
import type { MoveDetail } from "../api";
import Address from "../components/Address";
import Explain from "../components/Explain";
import type { MoveExplanation } from "../components/ExplainTypes";
import Timeline from "../components/Timeline";
import MoveChart from "../components/MoveChart";
import { Arrow, KindBadge } from "../components/MoveBits";
import Stat from "../components/Stat";
import UnusualTable from "../components/UnusualTable";
import {
  fmtCents,
  fmtCount,
  fmtKept,
  fmtPct0,
  fmtPp,
  fmtSigned,
  fmtUsd,
  fmtUsdExact,
  fmtUtc,
  WINDOW_LABELS,
} from "../format";
import { useApi } from "../useApi";

// One detected move: size and persistence, the exact start trade, the 1-minute price around
// it, who traded most inside it, and the first trades from the start trade onward. Later
// tickets (trade anomalies, the explainer) hang their output off this page.
export default function MovePage() {
  const { id } = useParams();
  const { data, error, loading } = useApi<MoveDetail>(`/api/moves/${id}`);
  const ex = useApi<MoveExplanation>(`/api/moves/${id}/explanation`);
  const [picked, setPicked] = useState<string | null>(null);

  if (loading) return <p className="state">Loading move…</p>;
  if (error || !data) return <p className="state error">Could not load this move: {error}.</p>;
  const { move: m, market, top_wallets: wallets, first_trades: trades } = data;
  const mins = Math.max(0, Math.round((m.end_ts - m.start_ts) / 60));

  return (
    <>
      <p className="crumb">
        <Link to="/moves">Moves</Link> / <Link to={`/markets/${market.id}`}>Market</Link>
      </p>
      <h1>
        <Arrow direction={m.direction} /> {market.question}
      </h1>
      <p className="lede">
        {market.event_title}
        {" · "}
        {WINDOW_LABELS[m.window] ?? m.window}
        {" · "}
        <KindBadge kind={m.kind} />
      </p>

      <div className="stats">
        <Stat label="Before → after" value={`${fmtCents(m.p_before)} → ${fmtCents(m.p_end)}`} />
        <Stat label="Change" value={fmtPp(m.delta_pp)} note={`${fmtSigned(m.delta_logit, 2)} logit`} />
        <Stat label="z-score" value={m.z.toFixed(1)} note={`${m.horizon_min}-minute horizon`} />
        <Stat label="Volume in move" value={fmtUsd(m.usd_volume)} note={`${mins} min long`} />
        <Stat label="Trades" value={fmtCount(m.n_trades)} />
        <Stat label="Wallets" value={fmtCount(m.n_wallets)} />
        <Stat
          label="Kept after 6 h"
          value={fmtKept(m.retained)}
          note={`1 h ${fmtCents(m.p_1h)}, 6 h ${fmtCents(m.p_6h)}${m.p_6h_observed ? "" : " (data ends sooner)"}`}
        />
      </div>

      <p className="start">
        Start: <span className="mono">{fmtUtc(m.start_ts, true)} UTC · block {m.start_block.toLocaleString("en-US")}</span>
        <span className="muted"> · log index {m.start_log_index} · found by the {startHow(m.start_method)}</span>
      </p>

      <div className="section-head">
        <h2>YES price, 1-minute</h2>
        <span className="muted">From 2 h before the start to 2 h after the end. Times in UTC</span>
      </div>
      {data.series.length === 0 ? <p className="state">No trades in this window.</p> : <MoveChart series={data.series} move={m} />}

      <div className="explain-grid">
        <section>
          <div className="section-head">
            <h2>Timeline</h2>
            <span className="muted">Exact for trades, about ±15 min for news. Times in UTC</span>
          </div>
          {ex.loading && <p className="state">Loading timeline…</p>}
          {ex.error === "Not found" && (
            <p className="state">No timeline was built for this move: it is outside the explainer's set of moves.</p>
          )}
          {ex.error && ex.error !== "Not found" && <p className="state error">Could not load the timeline: {ex.error}.</p>}
          {ex.data && <Timeline data={ex.data} highlight={picked} />}
        </section>
        <section>
          <div className="section-head">
            <h2>Explanation</h2>
            <span className="muted">Descriptive, not a finding about any trader</span>
          </div>
          {ex.loading && <p className="state">Loading explanation…</p>}
          {ex.error === "Not found" && <p className="state">No explanation for this move.</p>}
          {ex.error && ex.error !== "Not found" && <p className="state error">Could not load the explanation.</p>}
          {ex.data && <Explain data={ex.data} active={picked} onPick={setPicked} />}
        </section>
      </div>

      <div className="section-head">
        <h2>Before the move</h2>
        <span className="muted">
          Orders in the same direction in the 6 hours before the start trade, best Pre-move score first. Scores describe
          how the order looked at the time; they are not evidence of anything.
        </span>
      </div>
      {data.pre_move_orders.length === 0 ? (
        <p className="state">No scored orders in this direction in the 6 hours before the start.</p>
      ) : (
        <UnusualTable items={data.pre_move_orders} showBefore />
      )}

      <div className="section-head">
        <h2>Top wallets in the move</h2>
        <span className="muted">
          By USD traded as maker or taker. Each trade has two sides, so shares add up to 200%. Total {fmtUsdExact(data.total_usd)}
        </span>
      </div>
      {wallets.length === 0 ? (
        <p className="state">No trades in the move.</p>
      ) : (
        <table className="narrow">
          <thead>
            <tr>
              <th>Wallet</th>
              <th className="num">USD</th>
              <th className="num">Share of volume</th>
              <th className="num">Trades</th>
              <th className="num" title="YES-equivalent tokens bought (+) or sold (-); buying NO counts as selling YES">
                Net YES tokens
              </th>
            </tr>
          </thead>
          <tbody>
            {wallets.map((w) => (
              <tr key={w.wallet}>
                <td>
                  <Address value={w.wallet} />
                </td>
                <td className="num mono">{fmtUsdExact(w.usd_volume)}</td>
                <td className="num mono">{fmtPct0(w.share)}</td>
                <td className="num mono">{fmtCount(w.n_trades)}</td>
                <td className="num mono">{fmtSigned(w.net_yes_tokens)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <div className="section-head">
        <h2>First trades from the start</h2>
        <span className="muted">The first row is the start trade. Times in UTC</span>
      </div>
      {trades.length === 0 ? (
        <p className="state">No trades.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Time (UTC)</th>
              <th className="num">Block</th>
              <th className="num">Log</th>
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
                <td className="num mono">{t.block_number.toLocaleString("en-US")}</td>
                <td className="num mono">{t.log_index}</td>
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
    </>
  );
}

function startHow(method: string): string {
  if (method === "band") return "pre-move price band";
  if (method === "anchor_level") return "price band around the level at the anchor";
  return "first trade after the anchor (band test did not apply)";
}

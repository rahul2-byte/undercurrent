import { useState } from "react";
import { Link, useParams } from "react-router";
import type { MoveDetail } from "../api";
import Address from "../components/Address";
import Explain from "../components/Explain";
import type { MoveExplanation } from "../components/ExplainTypes";
import Timeline from "../components/Timeline";
import MoveChart from "../components/MoveChart";
import { KindBadge } from "../components/MoveBits";
import { PageHead, SectionHead, TableWrap } from "../components/Page";
import { Meter } from "../components/Inline";
import Term from "../components/Term";
import Stat from "../components/Stat";
import UnusualTable from "../components/UnusualTable";
import {
  fmtCents,
  fmtCount,
  fmtKept,
  fmtMinutes,
  fmtPct0,
  fmtPp,
  fmtSigned,
  fmtUsd,
  fmtUsdExact,
  fmtUtc,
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
        <Link to="/moves">Price moves</Link> / <Link to={`/markets/${market.id}`}>This market's page</Link>
      </p>
      <PageHead title={<span className="long">{market.question}</span>} aside={<KindBadge kind={m.kind} />} />
      <p className="summary">{inWords(m, mins)}</p>

      <SectionHead title="What the price did" note="YES price minute by minute, from 2 h before the start to 2 h after the end, with traded volume below. Times in UTC." />
      {data.series.length === 0 ? <p className="state">No trades in this window.</p> : <MoveChart series={data.series} move={m} />}

      <div className="stats">
        <Stat label={<Term k="pp">Change</Term>} value={fmtPp(m.delta_pp)} note={<>{fmtSigned(m.delta_logit, 2)} in <Term k="logit">log-odds</Term></>} />
        <Stat label={<>Against normal (<Term k="z">z-score</Term>)</>} value={`${m.z.toFixed(1)}×`} note={`measured over ${m.horizon_min} minutes`} />
        <Stat label="Traded during the move" value={fmtUsd(m.usd_volume)} note={`${fmtCount(m.n_trades)} trades, ${fmtCount(m.n_wallets)} wallets`} />
        <Stat
          label={<Term k="kept">Kept after 6 h</Term>}
          value={fmtKept(m.retained)}
          note={`${fmtCents(m.p_1h)} after 1 h, ${fmtCents(m.p_6h)} after 6 h${m.p_6h_observed ? "" : " (data ends sooner)"}`}
        />
      </div>
      <p className="note muted">
        Started {fmtUtc(m.start_ts, true)} UTC, block {m.start_block.toLocaleString("en-US")}, log index {m.start_log_index}. Found by the {startHow(m.start_method)}.
      </p>


      {ex.error === "Not found" ? (
        <>
          <SectionHead title="Possible explanation" />
          <p className="state">None. We built timelines for every lasting move and the largest reverted ones. This move is in neither group.</p>
        </>
      ) : (
      <div className="explain-grid">
        <section>
          <SectionHead title="What happened when" note="Trade times are exact; news times are within about 15 minutes." />
          {ex.loading && <p className="state">Loading timeline…</p>}
          {ex.error && <p className="state error">Could not load the timeline: {ex.error}.</p>}
          {ex.data && <Timeline data={ex.data} highlight={picked} />}
        </section>
        <section>
          <SectionHead title="Possible explanation" note="A description, not a finding about any trader." />
          {ex.loading && <p className="state">Loading explanation…</p>}
          {ex.error && <p className="state error">Could not load the explanation.</p>}
          {ex.data && <Explain data={ex.data} active={picked} onPick={setPicked} />}
        </section>
      </div>
      )}

      <SectionHead
        title="Orders just before the move"
        note="Orders in the same direction in the 6 hours before the start, highest pre-move score first. The scores describe how an order looked at the time; they are not evidence of anything."
      />
      {data.pre_move_orders.length === 0 ? (
        <p className="state">No scored orders in this direction in the 6 hours before the start.</p>
      ) : (
        <UnusualTable items={data.pre_move_orders} showBefore />
      )}

      <SectionHead
        title="Who traded during the move"
        note={`Largest wallets by USD traded, of ${fmtUsdExact(data.total_usd)} in total. Each trade has a buyer and a seller, so the shares add up to 200%.`}
      />
      {wallets.length === 0 ? (
        <p className="state">No trades in the move.</p>
      ) : (
        <TableWrap label="Largest wallets in the move">
        <table className="narrow">
          <thead>
            <tr>
              <th>Wallet</th>
              <th className="num">USD</th>
              <th className="num">Share of volume</th>
              <th className="num">Trades</th>
              <th className="num">YES tokens gained or lost</th>
            </tr>
          </thead>
          <tbody>
            {wallets.map((w) => (
              <tr key={w.wallet}>
                <td>
                  <Address value={w.wallet} />
                </td>
                <td className="num">{fmtUsdExact(w.usd_volume)}</td>
                <td className="num">{fmtPct0(w.share)}<Meter share={w.share} /></td>
                <td className="num">{fmtCount(w.n_trades)}</td>
                <td className="num">{fmtSigned(w.net_yes_tokens)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        </TableWrap>
      )}

      <details className="more-detail">
      <summary>First trades of the move, one by one</summary>
      <p className="note muted">The first row is the trade that started the move. Buying NO counts as selling YES.</p>
      {trades.length === 0 ? (
        <p className="state">No trades.</p>
      ) : (
        <TableWrap label="First trades">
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
                <td className="nowrap">{fmtUtc(t.timestamp, true)}</td>
                <td className="num">{t.block_number.toLocaleString("en-US")}</td>
                <td className="num">{t.log_index}</td>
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
      </details>
    </>
  );
}

// The whole move in two sentences, so that a reader needs no table to know what happened.
function inWords(m: MoveDetail["move"], mins: number): string {
  const took = mins < 1 ? "in under a minute" : `in ${fmtMinutes(mins)}`;
  const after = {
    information: m.p_6h_observed ? `Six hours later it was at ${fmtCents(m.p_6h)}.` : "The data ends before six hours had passed.",
    reverted: `The price then mostly went back: six hours later it was at ${fmtCents(m.p_6h)}.`,
    resolution: "The market was finishing: its question was being answered.",
  }[m.kind];
  return `The YES price ${m.direction === "up" ? "rose" : "fell"} from ${fmtCents(m.p_before)} to ${fmtCents(m.p_end)} ${took}. ${after}`;
}

function startHow(method: string): string {
  if (method === "band") return "pre-move price band";
  if (method === "anchor_level") return "price band around the level at the anchor";
  return "first trade after the anchor (band test did not apply)";
}

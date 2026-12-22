import Address from "../components/Address";
import Loading from "../components/Loading";
import Reasons from "../components/Reasons";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { Arrow } from "../components/MoveBits";
import { PageHead, SectionHead, TableWrap } from "../components/Page";
import Stat from "../components/Stat";
import Term from "../components/Term";
import WalletChart from "../components/WalletChart";
import WalletEdge from "../components/WalletEdge";
import { fmtCents, fmtCount, fmtStamp, fmtUsd, fmtUsdExact, shorten, WINDOW_LABELS } from "../format";
import { useApi } from "../useApi";
import { fmtLogit, type PeriodStats, type WalletProfile } from "../walletApi";
import "../data.css";

// One wallet: who it is and its key figures, the edge panel (per period), the cumulative markout
// chart, then markets and orders.
export default function WalletPageView() {
  const { address = "" } = useParams();
  const { data, error, loading } = useApi<WalletProfile>(`/api/wallets/${address}`);
  const [period, setPeriod] = useState<string | null>(null);

  if (loading) return <Loading what="this wallet" />;
  if (error || !data) return <p className="state error">Could not load this wallet: {error}</p>;

  const p = data.periods.find((x) => x.period === period) ?? data.periods.find((x) => x.period === "recent_2026") ?? data.periods[0];
  return (
    <>
      <p className="crumb">
        <Link to="/wallets">Traders</Link>
      </p>
      <PageHead
        title="Trader"
        tab={`Wallet ${shorten(data.wallet)}`}
        aside={
          <div className="who">
            <Address value={data.wallet} link={false} />
            <span className="mono muted">{data.wallet}</span>
          </div>
        }
      >
        {inWords(p)}
      </PageHead>

      <div className="controls">
        <div className="toggle" role="group" aria-label="Period">
          {data.periods.map((x) => (
            <button key={x.period} type="button" className={x.period === p.period ? "on" : ""} aria-pressed={x.period === p.period} onClick={() => setPeriod(x.period)}>
              {x.label}
            </button>
          ))}
        </div>
      </div>
      <div className="stats key-figures">
        <Stat label="Orders" value={fmtCount(p.n_orders)} />
        <Stat label="Markets" value={fmtCount(p.n_markets)} />
        <Stat label="Volume" value={fmtUsd(p.usd)} />
      </div>

      <h2>Skill or luck?</h2>
      <WalletEdge p={p} />

      {data.wash.available && (
        <>
          <h2>Wash-like trades</h2>
          <WashNote wash={data.wash} />
        </>
      )}

      <SectionHead title={"Running total of 6\u00a0h gains and losses"} note={<>Each order adds its <Term k="markout">6 h markout</Term> in approximate USD.</>} />
      {data.series.length === 0 ? (
        <p className="state">No orders with an observed 6 h markout, so there is no line to draw.</p>
      ) : (
        <WalletChart series={data.series} />
      )}
      <p className="muted note">{data.series_note}</p>

      <h2>Markets traded</h2>
      <TableWrap label="Markets traded">
      <table className="d-table">
        <thead>
          <tr>
            <th>Market</th>
            <th>Window</th>
            <th className="num">Orders</th>
            <th className="num">Volume</th>
            <th className="num"><Term k="markout">6 h markout</Term></th>
          </tr>
        </thead>
        <tbody>
          {data.markets.map((m) => (
            <tr key={`${m.market_id}-${m.window}`}>
              <td className="wide full">
                <Link to={`/markets/${m.market_id}`}>{m.question ?? m.market_id}</Link>
              </td>
              <td>{WINDOW_LABELS[m.window] ?? m.window}</td>
              <td className="num" data-label="Orders">{fmtCount(m.n_orders)}</td>
              <td className="num" data-label="Volume">{fmtUsd(m.usd)}</td>
              <td className="num lead" data-label="6 h markout">{fmtLogit(m.mean_markout_6h)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </TableWrap>

      <SectionHead title="Recent orders" note="The last three number columns say how far the price moved the order's way after 1, 6 and 24 hours, in log-odds." />
      <TableWrap label="Recent orders">
      <table className="d-table">
        <thead>
          <tr>
            <th>Time (UTC)</th>
            <th>Market</th>
            <th>Pushes YES</th>
            <th className="num">Price</th>
            <th className="num">USD</th>
            <th className="num">1 h</th>
            <th className="num">6 h</th>
            <th className="num">24 h</th>
            <th>Why it stands out</th>
          </tr>
        </thead>
        <tbody>
          {data.orders.map((o) => (
            <tr key={`${o.block_number}-${o.log_index}`}>
              <td className="nowrap full">{fmtStamp(o.ts)}</td>
              <td className="wide full">
                <Link to={`/markets/${o.market_id}`}>{o.question ?? o.market_id}</Link>
              </td>
              <td className="nowrap" data-label="Pushes YES">
                <Arrow direction={o.direction > 0 ? "up" : "down"} />
              </td>
              <td className="num" data-label="Price">{fmtCents(o.price)}</td>
              <td className="num" data-label="USD">{fmtUsdExact(o.usd)}</td>
              <td className="num" data-label="1 h">{fmtLogit(o.markout_1h)}</td>
              <td className="num lead" data-label="6 h">{fmtLogit(o.markout_6h)}</td>
              <td className="num" data-label="24 h">{fmtLogit(o.markout_24h)}</td>
              <td className="reason-cell full">
                <Reasons items={o.reasons} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      </TableWrap>
      <p className="muted note">
        Positive means the price moved the order's way. "n/a" means no later trade, or the data ended first.
      </p>
    </>
  );
}

// How much of the wallet's volume fits a wash-like pattern, and which groups it belongs to. A wallet
// can be in a linked group with no wash-like volume at all.
function WashNote({ wash }: { wash: WalletProfile["wash"] }) {
  const cluster = wash.cluster_id && <>cluster <span className="mono">{wash.cluster_id}</span></>;
  const linked = wash.linked_group_id && <>linked group <span className="mono">{wash.linked_group_id}</span></>;
  const groups = (cluster || linked) && (
    <>
      {" "}It is in {cluster}
      {cluster && linked && " and "}
      {linked}.
    </>
  );
  if (!wash.wash_usd)
    return (
      <p className="muted">
        None of this wallet's trades fit a wash-like pattern.{groups}
      </p>
    );
  return (
    <p>
      <span className="hot">{fmtUsd(wash.wash_usd)}</span> of its volume
      {wash.wash_share !== null && ` (${(wash.wash_share * 100).toFixed(0)}%)`} matches a wash pattern.{groups} This is a statistical pattern, not a finding
      about anyone.
    </p>
  );
}

// What the price did after this wallet's orders in the chosen period, in a sentence or two.
function inWords(p: PeriodStats): string {
  const avg = p.mean_markout; // the plain average: the edge is pulled toward the group and can differ in sign
  if (avg === null) return "No order has an observed price 6 hours later, so there is nothing to judge.";
  return `On average the price ${avg >= 0 ? "moved this wallet's way" : "moved against this wallet"} in the 6 hours after its orders.${p.tested ? "" : " It traded too few markets or orders to test that against luck."}`;
}

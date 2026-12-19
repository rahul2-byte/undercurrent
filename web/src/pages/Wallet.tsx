import Reasons from "../components/Reasons";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { Arrow } from "../components/MoveBits";
import { PageHead, SectionHead, TableWrap } from "../components/Page";
import Term from "../components/Term";
import WalletChart from "../components/WalletChart";
import WalletEdge from "../components/WalletEdge";
import { fmtCents, fmtCount, fmtUsd, fmtUsdExact, fmtUtc, shorten, WINDOW_LABELS } from "../format";
import { useApi } from "../useApi";
import { fmtLogit, type PeriodStats, type WalletProfile } from "../walletApi";

// One wallet: header, the edge panel (per period), the cumulative markout chart, markets and orders.
export default function WalletPageView() {
  const { address = "" } = useParams();
  const { data, error, loading } = useApi<WalletProfile>(`/api/wallets/${address}`);
  const [period, setPeriod] = useState<string | null>(null);

  if (loading) return <p className="state">Loading wallet…</p>;
  if (error || !data) return <p className="state error">Could not load this wallet: {error}</p>;

  const p = data.periods.find((x) => x.period === period) ?? data.periods.find((x) => x.period === "recent_2026") ?? data.periods[0];
  return (
    <>
      <p className="crumb">
        <Link to="/wallets">Traders</Link>
      </p>
      <PageHead title={`Wallet ${shorten(data.wallet)}`} />
      <p className="muted">
        <span className="mono" style={{ overflowWrap: "anywhere" }}>{data.wallet}</span>
      </p>
      <p className="summary">{inWords(p)}</p>

      <SectionHead title="Skill or luck?">
        <div className="toggle" role="group" aria-label="Period">
          {data.periods.map((x) => (
            <button key={x.period} type="button" className={x.period === p.period ? "on" : ""} aria-pressed={x.period === p.period} onClick={() => setPeriod(x.period)}>
              {x.label}
            </button>
          ))}
        </div>
      </SectionHead>
      <WalletEdge p={p} />

      {data.wash.available && (
        <>
          <h2>Wash-like trades</h2>
          {data.wash.wash_usd === null ? (
            <p className="muted">None of this wallet's trades fit a wash-like pattern.</p>
          ) : (
            <p>
              <span className="hot">{fmtUsd(data.wash.wash_usd)}</span> of its volume
              {data.wash.wash_share !== null && ` (${(data.wash.wash_share * 100).toFixed(0)}%)`} matches a wash pattern
              {data.wash.cluster_id && <> in cluster <span className="mono">{data.wash.cluster_id}</span></>}
              {data.wash.linked_group_id && <> linked group <span className="mono">{data.wash.linked_group_id}</span></>}.
              This is a statistical pattern, not a finding about anyone.
            </p>
          )}
        </>
      )}

      <SectionHead title="Running total of 6 h gains and losses" note={<>Each order adds its <Term k="markout">6 h markout</Term> in approximate USD.</>} />
      {data.series.length === 0 ? (
        <p className="state">No orders with an observed 6 h markout.</p>
      ) : (
        <WalletChart series={data.series} />
      )}
      <p className="muted note">{data.series_note}</p>

      <h2>Markets traded</h2>
      <TableWrap label="Markets traded">
      <table>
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
              <td className="wide">
                <Link to={`/markets/${m.market_id}`}>{m.question ?? m.market_id}</Link>
              </td>
              <td>{WINDOW_LABELS[m.window] ?? m.window}</td>
              <td className="num">{fmtCount(m.n_orders)}</td>
              <td className="num">{fmtUsd(m.usd)}</td>
              <td className="num">{fmtLogit(m.mean_markout_6h)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </TableWrap>

      <SectionHead title="Recent orders" note="The last three number columns say how far the price moved the order's way after 1, 6 and 24 hours, in log-odds." />
      <TableWrap label="Recent orders">
      <table>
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
              <td className="nowrap">{fmtUtc(o.ts, true)}</td>
              <td className="wide">
                <Link to={`/markets/${o.market_id}`}>{o.question ?? o.market_id}</Link>
              </td>
              <td className="nowrap">
                <Arrow direction={o.direction > 0 ? "up" : "down"} />
              </td>
              <td className="num">{fmtCents(o.price)}</td>
              <td className="num">{fmtUsdExact(o.usd)}</td>
              <td className="num">{fmtLogit(o.markout_1h)}</td>
              <td className="num">{fmtLogit(o.markout_6h)}</td>
              <td className="num">{fmtLogit(o.markout_24h)}</td>
              <td className="reason-cell">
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

// The wallet in two sentences for the chosen period.
function inWords(p: PeriodStats): string {
  const n = `${fmtCount(p.n_orders)} ${p.n_orders === 1 ? "order" : "orders"} in ${fmtCount(p.n_markets)} ${p.n_markets === 1 ? "market" : "markets"}, ${fmtUsd(p.usd)} in total.`;
  const avg = p.mean_markout; // the plain average: the edge is pulled toward the group and can differ in sign
  if (avg === null) return `${n} No order has an observed price 6 hours later, so there is nothing to judge.`;
  return `${n} On average the price ${avg >= 0 ? "moved this wallet's way" : "moved against this wallet"} in the 6 hours after its orders.${p.tested ? "" : " It traded too few markets or orders to test that against luck."}`;
}

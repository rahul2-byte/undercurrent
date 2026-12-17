import { useState } from "react";
import { Link, useParams } from "react-router";
import Address from "../components/Address";
import { Arrow } from "../components/MoveBits";
import Stat from "../components/Stat";
import WalletChart from "../components/WalletChart";
import WalletEdge from "../components/WalletEdge";
import { fmtCents, fmtCount, fmtUsd, fmtUsdExact, fmtUtc, WINDOW_LABELS } from "../format";
import { useApi } from "../useApi";
import { fmtLogit, type WalletProfile } from "../walletApi";
import "../wallets.css";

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
      <div className="wallet-head">
        <h1>Wallet</h1>
        <Address value={data.wallet} link={false} />
        <span className="muted mono">{data.wallet}</span>
      </div>
      <div className="stats">
        <Stat label="Orders" value={fmtCount(p.n_orders)} note={p.label} />
        <Stat label="Markets" value={fmtCount(p.n_markets)} />
        <Stat label="Volume as taker" value={fmtUsd(p.usd)} />
        <Stat label="6 h edge" value={fmtLogit(p.edge)} note="shrunk markout" />
        <Stat label="Age in our data" value={p.age_days === null ? "n/a" : `${p.age_days.toFixed(0)} days`} />
      </div>

      <h2>Edge</h2>
      <div className="tabs period-tabs">
        <div className="toggle" role="group" aria-label="Period">
          {data.periods.map((x) => (
            <button key={x.period} type="button" className={x.period === p.period ? "on" : ""} onClick={() => setPeriod(x.period)}>
              {x.label}
            </button>
          ))}
        </div>
      </div>
      <WalletEdge p={p} />

      {data.wash.available && (
        <>
          <h2>Wash-pattern screen</h2>
          {data.wash.wash_usd === null ? (
            <p className="muted">This wallet was not flagged by the wash-pattern screen.</p>
          ) : (
            <p>
              <span className="hot mono">{fmtUsd(data.wash.wash_usd)}</span> of its volume
              {data.wash.wash_share !== null && ` (${(data.wash.wash_share * 100).toFixed(0)}%)`} matches a wash pattern
              {data.wash.cluster_id && <> in cluster <span className="mono">{data.wash.cluster_id}</span></>}
              {data.wash.linked_group_id && <> linked group <span className="mono">{data.wash.linked_group_id}</span></>}.
              This is a statistical pattern, not a finding about anyone.
            </p>
          )}
        </>
      )}

      <h2>Cumulative 6 h markout</h2>
      {data.series.length === 0 ? (
        <p className="state">No orders with an observed 6 h markout.</p>
      ) : (
        <WalletChart series={data.series} />
      )}
      <p className="muted note">{data.series_note}</p>

      <h2>Markets traded</h2>
      <table>
        <thead>
          <tr>
            <th>Market</th>
            <th>Window</th>
            <th className="num">Orders</th>
            <th className="num">Volume</th>
            <th className="num" title="USD-weighted 6 h markout in this market">6 h markout</th>
          </tr>
        </thead>
        <tbody>
          {data.markets.map((m) => (
            <tr key={`${m.market_id}-${m.window}`}>
              <td className="wide">
                <Link to={`/markets/${m.market_id}`}>{m.question ?? m.market_id}</Link>
              </td>
              <td>{WINDOW_LABELS[m.window] ?? m.window}</td>
              <td className="num mono">{fmtCount(m.n_orders)}</td>
              <td className="num mono">{fmtUsd(m.usd)}</td>
              <td className="num mono">{fmtLogit(m.mean_markout_6h)}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <h2>Recent orders</h2>
      <table>
        <thead>
          <tr>
            <th>Time (UTC)</th>
            <th>Market</th>
            <th title="Direction on the YES scale">YES</th>
            <th className="num">Price</th>
            <th className="num">USD</th>
            <th className="num">1 h</th>
            <th className="num">6 h</th>
            <th className="num">24 h</th>
            <th>Why</th>
          </tr>
        </thead>
        <tbody>
          {data.orders.map((o) => (
            <tr key={`${o.block_number}-${o.log_index}`}>
              <td className="mono nowrap">{fmtUtc(o.ts, true)}</td>
              <td className="wide">
                <Link to={`/markets/${o.market_id}`}>{o.question ?? o.market_id}</Link>
              </td>
              <td className="nowrap">
                <Arrow direction={o.direction > 0 ? "up" : "down"} />
              </td>
              <td className="num mono">{fmtCents(o.price)}</td>
              <td className="num mono">{fmtUsdExact(o.usd)}</td>
              <td className="num mono">{fmtLogit(o.markout_1h)}</td>
              <td className="num mono">{fmtLogit(o.markout_6h)}</td>
              <td className="num mono">{fmtLogit(o.markout_24h)}</td>
              <td className="reason-cell">
                {o.reasons.length === 0 ? (
                  <span className="dim">no single standout</span>
                ) : (
                  <ul className="reasons">
                    {o.reasons.map((r) => (
                      <li key={r}>{r}</li>
                    ))}
                  </ul>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted note">
        Markouts are in logit units, in the order's own direction: positive means the price moved its way. A blank
        markout means no later trade, or the data ended first.
      </p>
    </>
  );
}

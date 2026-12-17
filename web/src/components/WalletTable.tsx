import { fmtCount, fmtUsd } from "../format";
import { fmtCi, fmtLogit, fmtPercentile, fmtQ, isSignificant, type WalletRow } from "../walletApi";
import Address from "./Address";

// The trader feed. Amber marks a significant edge (q < 0.1) and a top-1% unusual score.
// Edge is the shrunk 6 h markout in logit units; the interval is the 95% range of the shrunk value.
export default function WalletTable({ items }: { items: WalletRow[] }) {
  return (
    <table>
      <thead>
        <tr>
          <th>Wallet</th>
          <th className="num">Orders</th>
          <th className="num">Markets</th>
          <th className="num">Volume</th>
          <th className="num" title="Shrunk 6 h markout, in logit units; positive means the price moved its way">
            Edge
          </th>
          <th className="num" title="95% interval of the shrunk edge">
            Edge 95% range
          </th>
          <th className="num" title="Benjamini-Hochberg q-value of the luck test. Below 0.1 means unlikely to be luck.">
            q
          </th>
          <th className="num" title="Isolation Forest percentile among wallets of the first recent period">
            Unusual
          </th>
          <th>Why</th>
        </tr>
      </thead>
      <tbody>
        {items.map((w) => (
          <tr key={`${w.wallet}-${w.period}`}>
            <td>
              <Address value={w.wallet} />
            </td>
            <td className="num mono">{fmtCount(w.n_orders)}</td>
            <td className="num mono">{fmtCount(w.n_markets)}</td>
            <td className="num mono">{fmtUsd(w.usd)}</td>
            <td className="num mono">{fmtLogit(w.edge)}</td>
            <td className="num mono nowrap">{fmtCi(w.edge_lo, w.edge_hi)}</td>
            <td className={`num mono${isSignificant(w.q_value) ? " hot" : ""}`}>{fmtQ(w.q_value)}</td>
            <td className={`num mono${w.anomaly_pct !== null && w.anomaly_pct >= 0.99 ? " hot" : ""}`}>
              {fmtPercentile(w.anomaly_pct)}
            </td>
            <td className="reason-cell">
              {w.reasons.length === 0 ? <span className="dim">no single standout</span> : w.reasons[0]}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

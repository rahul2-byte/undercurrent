import { fmtCount, fmtUsd } from "../format";
import { fmtCi, fmtLogit, fmtPercentile, fmtQ, isSignificant, type WalletRow } from "../walletApi";
import Address from "./Address";
import { EdgeMark } from "./Inline";
import { TableWrap } from "./Page";
import Term from "./Term";

// The trader feed. Each wallet's edge is drawn with its 95% range on one shared scale around zero:
// a solid dot means the range is clear of zero. Bold marks q < 0.1 and the top 1% unusual score.
export default function WalletTable({ items }: { items: WalletRow[] }) {
  // One scale for the whole page, so rows can be compared; at least ±1 so tiny edges look tiny.
  const scale = Math.max(1, ...items.flatMap((w) => [w.edge_lo, w.edge_hi, w.edge]).map((v) => Math.abs(v ?? 0)));
  return (
    <TableWrap label="Traders">
      <table>
        <thead>
          <tr>
            <th>
              <Term k="wallet">Wallet</Term>
            </th>
            <th className="num">Orders</th>
            <th className="num">Markets</th>
            <th className="num">Volume</th>
            <th>
              <Term k="edge">Edge</Term> with 95% range
            </th>
            <th className="num">Edge</th>
            <th className="num">
              Luck check (<Term k="qvalue">q</Term>)
            </th>
            <th className="num">
              <Term k="unusual">Unusual</Term>
            </th>
            <th>Why it stands out</th>
          </tr>
        </thead>
        <tbody>
          {items.map((w) => (
            <tr key={`${w.wallet}-${w.period}`}>
              <td>
                <Address value={w.wallet} />
              </td>
              <td className="num">{fmtCount(w.n_orders)}</td>
              <td className="num">{fmtCount(w.n_markets)}</td>
              <td className="num">{fmtUsd(w.usd)}</td>
              <td className="nowrap">
                <EdgeMark value={w.edge} lo={w.edge_lo} hi={w.edge_hi} scale={scale} />
              </td>
              <td className="num">
                {fmtLogit(w.edge)}
                <span className="sub">{fmtCi(w.edge_lo, w.edge_hi)}</span>
              </td>
              <td className={`num${isSignificant(w.q_value) ? " hot" : ""}`}>{fmtQ(w.q_value)}</td>
              <td className={`num${w.anomaly_pct !== null && w.anomaly_pct >= 0.99 ? " hot" : ""}`}>{fmtPercentile(w.anomaly_pct)}</td>
              <td className="reason-cell">{w.reasons.length === 0 ? <span className="dim">no single standout</span> : w.reasons[0]}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}

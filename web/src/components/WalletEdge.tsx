import { fmtUsd } from "../format";
import Stat from "./Stat";
import {
  fmtCi,
  fmtLogit,
  fmtPercentile,
  fmtQ,
  fmtShare,
  isSignificant,
  type PeriodStats,
} from "../walletApi";

// The edge panel of the wallet page: the luck verdict in plain words, then the numbers behind it.
export default function WalletEdge({ p }: { p: PeriodStats }) {
  const hot = isSignificant(p.q_value);
  return (
    <>
      <div className={`verdict${hot ? " hot" : ""}`}>
        <strong>{hot ? "Edge unlikely to be luck" : p.tested ? "Edge not distinguishable from luck" : "Not tested"}</strong>
        {p.verdict}
      </div>
      <div className="edge-grid">
        <Stat label="Edge (shrunk 6 h markout)" value={fmtLogit(p.edge)} note={`95% range ${fmtCi(p.edge_lo, p.edge_hi)}`} />
        <Stat label="Raw 6 h markout" value={fmtLogit(p.mean_markout)} note={p.t_stat === null ? "t n/a" : `cluster-robust t = ${p.t_stat.toFixed(1)}`} />
        <Stat label="q-value" value={fmtQ(p.q_value)} note={hot ? "below 0.1" : "0.1 is the bar"} />
        <Stat label="Unusual-trader score" value={fmtPercentile(p.anomaly_pct)} note="Isolation Forest percentile" />
        <Stat label="Share of orders in profit" value={fmtShare(p.hit_rate)} note="positive 6 h markout" />
        <Stat label="Hold-to-resolution return" value={p.roi_res === null ? "n/a" : `${(p.roi_res * 100).toFixed(0)}%`} note={`${p.n_roi} resolved orders`} />
        <Stat label="Volume in top market" value={fmtShare(p.top_share)} note={`concentration index ${p.hhi === null ? "n/a" : p.hhi.toFixed(2)}`} />
        <Stat label="Volume before a move" value={fmtShare(p.pre_move_share)} note="same-direction move within 6 h" />
        <Stat label="Volume as maker" value={fmtShare(p.maker_share)} note={`first order ${p.first_order_usd === null ? "n/a" : fmtUsd(p.first_order_usd)}`} />
      </div>
      {p.reasons.length > 0 && (
        <ul className="reasons">
          {p.reasons.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
      )}
    </>
  );
}

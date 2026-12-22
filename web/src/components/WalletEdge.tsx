import type { ReactNode } from "react";
import { fmtCents, fmtUsd } from "../format";
import "../data.css";
import { sentence } from "./Reasons";
import Stat from "./Stat";
import Term from "./Term";
import {
  fmtCi,
  fmtLogit,
  fmtPercentile,
  fmtQ,
  fmtShare,
  isSignificant,
  type PeriodStats,
} from "../walletApi";

// The edge panel of the wallet page: the edge with its range drawn wide, beside the luck verdict in
// plain words; then the numbers behind it. When edge after price exists, the two edges stand side
// by side instead, each with its own luck check, and one sentence says where the difference is from.
export default function WalletEdge({ p }: { p: PeriodStats }) {
  const hot = isSignificant(p.q_value);
  return (
    <>
      {p.edge_adj !== null ? <TwoEdges p={p} /> : <div className="card edge-card">
        <div>
          <div className="stat-label">
            <Term k="edge">Edge</Term>
          </div>
          <div className="edge-value">{fmtLogit(p.edge)}</div>
          <Interval value={p.edge} lo={p.edge_lo} hi={p.edge_hi} />
          <div className="stat-note">95% range {fmtCi(p.edge_lo, p.edge_hi)}</div>
        </div>
        <div className="edge-verdict">
          <strong>{hot ? "Edge unlikely to be luck" : p.tested ? "Edge not distinguishable from luck" : "Not tested"}</strong>
          <p>{p.verdict}</p>
          <div className="stat-label">
            Luck check (<Term k="qvalue">q-value</Term>)
          </div>
          <div className="edge-q">
            <span className={hot ? "hot" : undefined}>{fmtQ(p.q_value)}</span>
            <span className="stat-note">{hot ? "below 0.1" : "needs to be below 0.1"}</span>
          </div>
        </div>
      </div>}
      <div className="edge-grid">
        <Stat label={<>Plain average <Term k="markout">markout</Term></>} value={fmtLogit(p.mean_markout)} note={p.t_stat === null ? "t n/a" : `cluster-robust t = ${p.t_stat.toFixed(1)}`} />
        <Stat label="Hold-to-resolution return" value={p.roi_res === null ? "n/a" : `${(p.roi_res * 100).toFixed(0)}%`} note={`${p.n_roi} resolved orders`} />
        <Stat label="Volume in top market" value={fmtShare(p.top_share)} note={`concentration index ${p.hhi === null ? "n/a" : p.hhi.toFixed(2)}`} />
        <Stat label="Volume before a move" value={fmtShare(p.pre_move_share)} note="same-direction move within 6 h" />
        <Stat label="Volume as maker" value={fmtShare(p.maker_share)} note={`first order ${p.first_order_usd === null ? "n/a" : fmtUsd(p.first_order_usd)}`} />
        <Stat label="Unusual-trader score" value={fmtPercentile(p.anomaly_pct)} note="of all wallets scored" />
        <Stat label="Hit rate" value={fmtShare(p.hit_rate)} note={p.hit_price === null ? "orders with a positive 6 h markout" : `orders with a gain; ${fmtShare(p.hit_price)} usual at its prices`} />
      </div>
      {p.reasons.length > 0 && (
        <ul className="reasons edge-reasons">
          {p.reasons.map((r) => (
            <li key={r}>{sentence(r)}</li>
          ))}
        </ul>
      )}
    </>
  );
}

function TwoEdges({ p }: { p: PeriodStats }) {
  const both = isSignificant(p.q_value) && isSignificant(p.q_adj);
  const headline = !p.tested
    ? "Not tested: too few markets or orders for a luck check"
    : both
      ? "Passes the luck check before and after the price"
      : isSignificant(p.q_adj)
        ? "Passes only after the price"
        : isSignificant(p.q_value)
          ? "Passes only with the price left in"
          : "Not distinguishable from luck, before or after the price";
  return (
    <div className="card edge-pair">
      <strong className="edge-pair-head">{headline}</strong>
      <EdgeHalf term={<Term k="edgeAdj">Edge after price</Term>} value={p.edge_adj} lo={p.edge_adj_lo} hi={p.edge_adj_hi} q={p.tested ? p.q_adj : null} />
      <EdgeHalf term={<><Term k="edge">Edge</Term>, price left in</>} value={p.edge} lo={p.edge_lo} hi={p.edge_hi} q={p.tested ? p.q_value : null} />
      <p className="edge-pair-why">{difference(p)}</p>
    </div>
  );
}

// Where the two numbers part, in one sentence, from the plain averages (which add up exactly).
function difference(p: PeriodStats): string {
  if (p.buy_price === null || p.price_part === null || p.mean_markout === null || p.mean_markout_adj === null) return "The difference between the two is what orders at this wallet's buying prices tended to get.";
  const gained = p.mean_markout < 0.02 && p.mean_markout_adj > 0 ? " The price did not really move its way on average; it only did less badly than others." : "";
  return `In plain averages (before pulling thin records toward the group): orders at this wallet's buying prices (${fmtCents(p.buy_price)} on average) got ${fmtLogit(p.price_part)} and its own got ${fmtLogit(p.mean_markout)}, so ${fmtLogit(p.mean_markout_adj)} is left once the price is taken out.${gained}`;
}

function EdgeHalf({ term, value, lo, hi, q }: { term: ReactNode; value: number | null; lo: number | null; hi: number | null; q: number | null }) {
  return (
    <div>
      <div className="stat-label">{term}</div>
      <div className="edge-value">{fmtLogit(value)}</div>
      <Interval value={value} lo={lo} hi={hi} />
      <div className="stat-note">95% range {fmtCi(lo, hi)}</div>
      <div className="stat-note">
        Luck check (<Term k="qvalue">q</Term>): <span className={isSignificant(q) ? "hot" : undefined}>{fmtQ(q)}</span>
      </div>
    </div>
  );
}

// The same marks as in the trader list, across the whole card: a line at zero, the range, and a dot
// that is solid only when the range is clear of zero.
function Interval({ value, lo, hi }: { value: number | null; lo: number | null; hi: number | null }) {
  if (value === null) return null;
  const scale = Math.max(1, Math.abs(lo ?? 0), Math.abs(hi ?? 0), Math.abs(value)) * 1.08;
  const at = (v: number) => `${50 + (v / scale) * 50}%`;
  const clear = lo !== null && hi !== null && (lo > 0 || hi < 0);
  return (
    <div className="interval" role="img" aria-label={`Edge ${fmtLogit(value)}, 95% range ${fmtCi(lo, hi)}`}>
      <i className="interval-rail" />
      <i className="interval-zero" />
      {lo !== null && hi !== null && <i className="interval-span" style={{ left: at(lo), width: `${((hi - lo) / scale) * 50}%` }} />}
      <i className={`interval-dot${clear ? "" : " open"}`} style={{ left: at(value) }} />
      <span>0</span>
    </div>
  );
}

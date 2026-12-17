import { Link } from "react-router";
import type { PreMoveOrder, UnusualOrder, UnusualOrderRow } from "../api";
import { fmtCents, fmtMinutes, fmtProb, fmtTop, fmtUsdExact, fmtUtc, SPLIT_LABELS } from "../format";
import Address from "./Address";
import { Arrow } from "./MoveBits";

type Row = UnusualOrder | UnusualOrderRow | PreMoveOrder;

// Scored orders with the reasons the score came from. Amber marks the top 1% on either score.
// "Set" says which part of the time split the order sits in: scores of training orders are
// in-sample, so only "test" rows are an honest out-of-time result.
export default function UnusualTable({
  items,
  showMarket = false,
  showBefore = false,
}: {
  items: Row[];
  showMarket?: boolean;
  showBefore?: boolean;
}) {
  return (
    <table>
      <thead>
        <tr>
          {showBefore && <th className="num">Before start</th>}
          <th>Time (UTC)</th>
          {showMarket && <th>Market</th>}
          <th title="Direction of the order on the YES scale">YES</th>
          <th className="num">Price</th>
          <th className="num">USD</th>
          <th>Wallet</th>
          <th className="num" title="Percentile of the order's anomaly score (Isolation Forest, Model A)">
            Unusual
          </th>
          <th className="num" title="Probability that a move in the same direction starts within 6 hours (Model B)">
            Pre-move
          </th>
          <th>Why</th>
          <th title="Time split the order belongs to">Set</th>
        </tr>
      </thead>
      <tbody>
        {items.map((o) => (
          <tr key={`${o.block_number}-${o.log_index}`}>
            {showBefore && "minutes_before" in o && <td className="num mono">{fmtMinutes(o.minutes_before)}</td>}
            <td className="mono nowrap">{fmtUtc(o.ts, true)}</td>
            {showMarket && (
              <td className="wide">
                {"question" in o && o.question ? <Link to={`/markets/${o.market_id}`}>{o.question}</Link> : o.market_id}
              </td>
            )}
            <td className="nowrap" title={o.direction > 0 ? "pushes the YES price up" : "pushes the YES price down"}>
              <Arrow direction={o.direction > 0 ? "up" : "down"} />
            </td>
            <td className="num mono">{fmtCents(o.price)}</td>
            <td className="num mono">{fmtUsdExact(o.usd)}</td>
            <td>
              <Address value={o.taker} />
            </td>
            <td className={`num mono${o.score_a >= 0.99 ? " hot" : ""}`}>{fmtTop(o.score_a)}</td>
            <td className={`num mono${o.prob_b >= 0.05 ? " hot" : ""}`}>{fmtProb(o.prob_b)}</td>
            <td>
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
            <td className="set">{SPLIT_LABELS[o.split] ?? o.split}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

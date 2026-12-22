import Reasons from "./Reasons";
import { Link } from "react-router";
import type { PreMoveOrder, UnusualOrder, UnusualOrderRow } from "../api";
import { fmtCents, fmtMinutes, fmtProb, fmtStamp, fmtTop, fmtUsdExact, SPLIT_LABELS } from "../format";
import "../data.css";
import Address from "./Address";
import { Arrow } from "./MoveBits";
import { TableWrap } from "./Page";
import Term from "./Term";

type Row = UnusualOrder | UnusualOrderRow | PreMoveOrder;

// Scored orders with the reasons the score came from. Bold marks the top 1% on the unusual score
// and 5% or more on the pre-move score. "Set" says which part of the time split the order sits in:
// scores of training orders are in-sample, so only "test" rows are an honest later-period result.
// `outcome` swaps "Set" for what happened within 6 hours, for a list that holds later orders only.
// On a phone each row becomes a short block; `data-label` names the values the header named.
export default function UnusualTable({ items, showMarket = false, showBefore = false, outcome = false }: { items: Row[]; showMarket?: boolean; showBefore?: boolean; outcome?: boolean }) {
  return (
    <TableWrap label="Scored orders">
      <table className="d-table">
        <thead>
          <tr>
            {showBefore && <th className="num">Before start</th>}
            <th>{showMarket ? "Market and time (UTC)" : "Time (UTC)"}</th>
            <th className="num">
              <Term k="order">Order</Term>
            </th>
            <th>Why it stands out</th>
            <th className="num">
              <Term k="unusual">Unusual</Term>
            </th>
            <th className="num">
              <Term k="premove">Pre-move</Term>
            </th>
            <th>
              <Term k="wallet">Wallet</Term>
            </th>
            <th>{outcome ? "Within 6 hours" : <Term k="split">Set</Term>}</th>
          </tr>
        </thead>
        <tbody>
          {items.map((o) => (
            <tr key={`${o.block_number}-${o.log_index}`}>
              {showBefore && "minutes_before" in o && (
                <td className="num" data-label="Before start">
                  {fmtMinutes(o.minutes_before)}
                </td>
              )}
              {showMarket ? (
                <td className="wide full">
                  <Link to={`/markets/${o.market_id}`}>{"question" in o && o.question ? o.question : o.market_id}</Link>
                  <span className="sub">{fmtStamp(o.ts)}</span>
                </td>
              ) : (
                <td className="nowrap lead full">{fmtStamp(o.ts)}</td>
              )}
              <td className="num full">
                <span className="amount">{fmtUsdExact(o.usd)}</span>
                <span className="sub">
                  at {fmtCents(o.price)}, pushes YES <Arrow direction={o.direction > 0 ? "up" : "down"} />
                </span>
              </td>
              <td className="full">
                <Reasons items={o.reasons} />
              </td>
              <td className={`num${o.score_a >= 0.99 ? " hot" : ""}`} data-label="Unusual">
                {fmtTop(o.score_a)}
              </td>
              <td className={`num${o.prob_b >= 0.05 ? " hot" : ""}`} data-label="Pre-move">
                {fmtProb(o.prob_b)}
              </td>
              <td data-label="Wallet">
                <Address value={o.taker} />
              </td>
              {outcome ? (
                <td className={`set${o.label === 1 ? " hot" : ""}`} data-label="Within 6 hours">
                  {o.label === 1 ? "Moved its way" : o.label === 0 ? "No such move" : "Not known"}
                </td>
              ) : (
                <td className="set" data-label="Set">
                  {SPLIT_LABELS[o.split] ?? o.split}
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}

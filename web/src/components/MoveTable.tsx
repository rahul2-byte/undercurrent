import { Link } from "react-router";
import type { Move, MoveRow } from "../api";
import { fmtCents, fmtCount, fmtDate, fmtKept, fmtPp, fmtUsd, fmtUtc } from "../format";
import { KindBadge, Rail } from "./MoveBits";
import { TableWrap } from "./Page";
import Term from "./Term";

// Table of moves. The change is drawn on a fixed 0-100¢ line, so sizes and levels can be compared
// down the column; the market name and the change lead, the measurements stay quiet. On a market
// page the market column is left out, and on a list of one kind so is the kind. On a phone each row
// becomes a short stack (market.css).
export default function MoveTable({ items, showMarket = false, showKind = true }: { items: (Move | MoveRow)[]; showMarket?: boolean; showKind?: boolean }) {
  return (
    <TableWrap label="Price moves">
      <table className={`move-table${showMarket ? " with-market" : ""}`}>
        <thead>
          <tr>
            {showMarket && <th>Market</th>}
            <th>Started (UTC)</th>
            <th>
              <Term k="yes">Price of Yes</Term>, 0¢ to 100¢
            </th>
            <th className="num">
              <Term k="pp">Change</Term>
            </th>
            <th className="num">Traded</th>
            <th className="num">
              <Term k="z">z-score</Term>
            </th>
            <th className="num">
              <Term k="kept">Kept after 6 h</Term>
            </th>
            {showKind && <th>Kind</th>}
          </tr>
        </thead>
        <tbody>
          {items.map((m) => (
            <tr key={m.move_id}>
              {showMarket && (
                <td className="mv-name">
                  <Link to={`/moves/${m.move_id}`}>{"question" in m ? m.question : m.market_id}</Link>
                </td>
              )}
              <td className="mv-when">
                {showMarket ? fmtDate(m.start_ts) : <Link to={`/moves/${m.move_id}`}>{fmtDate(m.start_ts)}</Link>}
                <span className="sub">
                  {fmtUtc(m.start_ts, true).slice(11)}
                  {showMarket && (
                    <>
                      {" · "}
                      <Link to={`/markets/${m.market_id}`}>market</Link>
                    </>
                  )}
                </span>
              </td>
              <td className="mv-rail">
                <Rail from={m.p_before} to={m.p_end} />
              </td>
              <td className="num mv-change">
                {fmtCents(m.p_before)} to {fmtCents(m.p_end)}
                <span className="sub">{fmtPp(m.delta_pp)}</span>
              </td>
              <td className="num mv-money">
                {fmtUsd(m.usd_volume)}
                <span className="sub">
                  {fmtCount(m.n_trades)} {m.n_trades === 1 ? "trade" : "trades"}, {fmtCount(m.n_wallets)} {m.n_wallets === 1 ? "wallet" : "wallets"}
                </span>
              </td>
              <td className="num mv-z" data-label="z-score">
                {m.z.toFixed(1)}
              </td>
              <td className="num mv-kept" data-label="Kept">
                {fmtKept(m.retained)}
                {m.p_6h_observed ? "" : "*"}
              </td>
              {showKind && (
                <td className="mv-kind">
                  <KindBadge kind={m.kind} />
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}

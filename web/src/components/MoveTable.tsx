import { Link } from "react-router";
import type { Move, MoveRow } from "../api";
import { fmtCents, fmtCount, fmtKept, fmtPp, fmtUsd, fmtUtc } from "../format";
import { PriceTrack } from "./Inline";
import { KindBadge } from "./MoveBits";
import { TableWrap } from "./Page";
import Term from "./Term";

// Table of moves. The change is drawn on a fixed 0-100¢ track (hollow = before, solid = after),
// so sizes and levels can be compared down the column. On a market page the market column is left out.
export default function MoveTable({ items, showMarket = false }: { items: (Move | MoveRow)[]; showMarket?: boolean }) {
  return (
    <TableWrap label="Price moves">
      <table>
        <thead>
          <tr>
            <th>{showMarket ? "Market and start (UTC)" : "Start (UTC)"}</th>
            <th>
              <Term k="yes">YES price</Term>, 0¢ to 100¢
            </th>
            <th className="num">
              Before <span aria-hidden="true">→</span>
              <span className="sr-only">and</span> after
            </th>
            <th className="num">
              <Term k="pp">Change</Term>
            </th>
            <th className="num">
              <Term k="z">z-score</Term>
            </th>
            <th className="num">Traded</th>
            <th className="num">
              <Term k="kept">Kept after 6 h</Term>
            </th>
            <th>Kind</th>
          </tr>
        </thead>
        <tbody>
          {items.map((m) => (
            <tr key={m.move_id}>
              {showMarket ? (
                <td className="wide">
                  <Link to={`/moves/${m.move_id}`}>{"question" in m ? m.question : m.market_id}</Link>
                  <span className="sub">
                    {fmtUtc(m.start_ts, true)} · <Link to={`/markets/${m.market_id}`}>market</Link>
                  </span>
                </td>
              ) : (
                <td className="nowrap">
                  <Link to={`/moves/${m.move_id}`}>{fmtUtc(m.start_ts, true)}</Link>
                </td>
              )}
              <td className="nowrap">
                <PriceTrack from={m.p_before} to={m.p_end} />
              </td>
              <td className="num">
                {fmtCents(m.p_before)} → {fmtCents(m.p_end)}
              </td>
              <td className="num">{fmtPp(m.delta_pp)}</td>
              <td className="num">{m.z.toFixed(1)}</td>
              <td className="num">
                {fmtUsd(m.usd_volume)}
                <span className="sub">
                  {fmtCount(m.n_trades)} {m.n_trades === 1 ? "trade" : "trades"}, {fmtCount(m.n_wallets)} {m.n_wallets === 1 ? "wallet" : "wallets"}
                </span>
              </td>
              <td className="num">
                {fmtKept(m.retained)}
                {m.p_6h_observed ? "" : "*"}
              </td>
              <td className="nowrap">
                <KindBadge kind={m.kind} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}

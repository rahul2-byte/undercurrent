import { Link } from "react-router";
import type { Move, MoveRow } from "../api";
import { fmtCents, fmtCount, fmtKept, fmtPp, fmtUsd, fmtUtc } from "../format";
import { Arrow, KindBadge } from "./MoveBits";

// Dense table of moves. On the Moves page every row names its market; on a market page the
// market column is left out. Clicking the start time opens the move page.
export default function MoveTable({ items, showMarket = false }: { items: (Move | MoveRow)[]; showMarket?: boolean }) {
  return (
    <table>
      <thead>
        <tr>
          <th>Start (UTC)</th>
          {showMarket && <th>Market</th>}
          <th>Dir</th>
          <th className="num">Before</th>
          <th className="num">After</th>
          <th className="num">Change</th>
          <th className="num" title="Robust z-score of the change at the horizon that fired">z</th>
          <th className="num">Volume</th>
          <th className="num">Trades</th>
          <th className="num">Wallets</th>
          <th className="num" title="Share of the move still there 6 hours after it ended (* = less than 6 h of data)">
            Kept
          </th>
          <th>Kind</th>
        </tr>
      </thead>
      <tbody>
        {items.map((m) => (
          <tr key={m.move_id}>
            <td className="mono nowrap">
              <Link to={`/moves/${m.move_id}`}>{fmtUtc(m.start_ts, true)}</Link>
            </td>
            {showMarket && (
              <td className="wide">
                {"question" in m ? <Link to={`/markets/${m.market_id}`}>{m.question}</Link> : m.market_id}
              </td>
            )}
            <td>
              <Arrow direction={m.direction} />
            </td>
            <td className="num mono">{fmtCents(m.p_before)}</td>
            <td className="num mono">{fmtCents(m.p_end)}</td>
            <td className="num mono">{fmtPp(m.delta_pp)}</td>
            <td className="num mono">{m.z.toFixed(1)}</td>
            <td className="num mono">{fmtUsd(m.usd_volume)}</td>
            <td className="num mono">{fmtCount(m.n_trades)}</td>
            <td className="num mono">{fmtCount(m.n_wallets)}</td>
            <td className="num mono">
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
  );
}

import { Link } from "react-router";
import { fmtUsd } from "../format";
import "../data.css";
import type { WashMarketRow } from "./WashTypes";
import { Meter } from "./Inline";
import { TableWrap } from "./Page";
import Term from "./Term";

export const fmtShare = (x: number): string => (x >= 0.1 ? `${(x * 100).toFixed(0)}%` : `${(x * 100).toFixed(1)}%`);

export function breakdown(m: { self_usd: number; round_trip_usd: number; ring_usd: number }): string {
  const parts: string[] = [];
  if (m.self_usd > 0) parts.push(`self ${fmtUsd(m.self_usd)}`);
  if (m.round_trip_usd > 0) parts.push(`round trips ${fmtUsd(m.round_trip_usd)}`);
  if (m.ring_usd > 0) parts.push(`rings ${fmtUsd(m.ring_usd)}`);
  return parts.join(", ") || "none";
}

// The bar is the wash-like share of a market's volume, amber like wash-like volume everywhere. The
// share is the number that matters, so it comes right after the market; the sums are quieter. On a
// phone each market becomes a short block.
export function WashMarketTable({ items }: { items: WashMarketRow[] }) {
  return (
    <TableWrap label="Markets with wash-like volume">
      <table className="d-table">
        <thead>
          <tr>
            <th>Market</th>
            <th>
              <Term k="wash">Wash-like</Term> share of volume
            </th>
            <th className="num">Wash-like</th>
            <th className="num">Reported</th>
            <th className="num">What is left</th>
            <th>By pattern</th>
          </tr>
        </thead>
        <tbody>
          {items.map((m) => (
            <tr key={m.market_id}>
              <td className="wide full">
                <Link to={`/markets/${m.market_id}`}>{m.question ?? m.market_id}</Link>
                {!m.is_focus && <span className="sub">short-horizon market</span>}
              </td>
              <td className={`nowrap lead full share-cell${m.wash_share >= 0.1 ? " hot" : ""}`}>
                <span>{fmtShare(m.wash_share)}</span>
                <Meter share={m.wash_share} wash width={120} />
              </td>
              <td className="num" data-label="Wash-like">
                {fmtUsd(m.wash_usd)}
              </td>
              <td className="num" data-label="Reported">
                {fmtUsd(m.reported_usd)}
              </td>
              <td className="num" data-label="What is left">
                {fmtUsd(m.adjusted_usd)}
              </td>
              <td className="quiet full">{breakdown(m)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}

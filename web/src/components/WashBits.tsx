import { Link } from "react-router";
import { fmtUsd } from "../format";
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

// The bar is the wash-like share of a market's volume, hatched like wash-like volume everywhere.
export function WashMarketTable({ items }: { items: WashMarketRow[] }) {
  return (
    <TableWrap label="Markets with wash-like volume">
      <table>
        <thead>
          <tr>
            <th>Market</th>
            <th>
              <Term k="wash">Wash-like</Term> share of volume
            </th>
            <th className="num">Reported</th>
            <th className="num">Wash-like</th>
            <th className="num">What is left</th>
            <th>By pattern</th>
          </tr>
        </thead>
        <tbody>
          {items.map((m) => (
            <tr key={m.market_id}>
              <td className="wide">
                <Link to={`/markets/${m.market_id}`}>{m.question ?? m.market_id}</Link>
                {!m.is_focus && <span className="sub">short-horizon market</span>}
              </td>
              <td className={`nowrap${m.wash_share >= 0.1 ? " hot" : ""}`}>
                <span style={{ display: "inline-block", width: 40 }}>{fmtShare(m.wash_share)}</span>
                <Meter share={m.wash_share} hatched width={120} />
              </td>
              <td className="num">{fmtUsd(m.reported_usd)}</td>
              <td className="num">{fmtUsd(m.wash_usd)}</td>
              <td className="num">{fmtUsd(m.adjusted_usd)}</td>
              <td className="muted">{breakdown(m)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}

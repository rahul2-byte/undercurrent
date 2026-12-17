import { Link } from "react-router";
import { fmtUsd } from "../format";
import type { WashMarketRow } from "./WashTypes";
import "../wash.css";

export const fmtShare = (x: number): string => (x >= 0.1 ? `${(x * 100).toFixed(0)}%` : `${(x * 100).toFixed(1)}%`);

// A share with a small amber bar next to it.
export function ShareBar({ share }: { share: number }) {
  return (
    <span className={share >= 0.1 ? "wash-share" : undefined}>
      {fmtShare(share)}
      <span className="wash-bar" aria-hidden="true">
        <span style={{ width: `${Math.min(100, share * 100)}%` }} />
      </span>
    </span>
  );
}

export function breakdown(m: { self_usd: number; round_trip_usd: number; ring_usd: number }): string {
  const parts: string[] = [];
  if (m.self_usd > 0) parts.push(`self ${fmtUsd(m.self_usd)}`);
  if (m.round_trip_usd > 0) parts.push(`round trips ${fmtUsd(m.round_trip_usd)}`);
  if (m.ring_usd > 0) parts.push(`rings ${fmtUsd(m.ring_usd)}`);
  return parts.join(", ") || "none";
}

export function WashMarketTable({ items }: { items: WashMarketRow[] }) {
  return (
    <table>
      <thead>
        <tr>
          <th>Market</th>
          <th className="num">Reported</th>
          <th className="num">Wash-like</th>
          <th className="num">Share</th>
          <th className="num">Adjusted</th>
          <th>By type</th>
        </tr>
      </thead>
      <tbody>
        {items.map((m) => (
          <tr key={m.market_id}>
            <td className="wide">
              <Link to={`/markets/${m.market_id}`}>{m.question ?? m.market_id}</Link>
              {!m.is_focus && <span className="muted"> · short-horizon</span>}
            </td>
            <td className="num mono">{fmtUsd(m.reported_usd)}</td>
            <td className="num mono">{fmtUsd(m.wash_usd)}</td>
            <td className="num mono">
              <ShareBar share={m.wash_share} />
            </td>
            <td className="num mono">{fmtUsd(m.adjusted_usd)}</td>
            <td className="muted">{breakdown(m)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

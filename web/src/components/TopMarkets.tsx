import { useEffect, useState } from "react";
import { Link } from "react-router";
import type { MarketSummary } from "../api";
import { fmtUsd } from "../format";
import { fmtShare } from "./WashBits";
import type { MarketWash } from "./WashTypes";

// The biggest markets by reported volume, with the wash-like part of each bar hatched. Ranking by
// reported volume alone would present markets that are almost all wash-like as the most popular.
export function useWashShares(items: MarketSummary[]): Record<string, number> | null {
  const [shares, setShares] = useState<Record<string, number> | null>(null);
  const ids = items.map((m) => m.id).join(",");
  useEffect(() => {
    setShares(null);
    if (!ids) return;
    const ctrl = new AbortController();
    Promise.all(
      ids.split(",").map(async (id): Promise<[string, number] | null> => {
        // One failed request leaves one bar plain; the others keep their hatched part.
        const r = await fetch(`/api/markets/${id}/wash`, { signal: ctrl.signal }).catch(() => null);
        if (!r?.ok) return null;
        const w = (await r.json()) as MarketWash;
        return w.available && w.wash_share !== null && w.wash_share !== undefined ? [id, w.wash_share] : null;
      }),
    )
      .then((all) => {
        if (!ctrl.signal.aborted) setShares(Object.fromEntries(all.filter((x) => x !== null)));
      })
      .catch(() => {
        // Unreadable answer: the bars stay without the hatched part.
      });
    return () => ctrl.abort();
  }, [ids]);
  return shares;
}

export default function TopMarkets({ items, shares }: { items: MarketSummary[]; shares: Record<string, number> | null }) {
  const max = Math.max(...items.map((m) => m.usd_volume), 1);
  return (
    <ol className="bar-list">
      {items.map((m) => {
        const s = shares?.[m.id] ?? 0;
        return (
          <li key={m.id}>
            <Link to={`/markets/${m.id}`}>{m.question}</Link>
            <span className="bar-row">
              <span className="bar" style={{ width: `${(m.usd_volume / max) * 100}%` }} aria-hidden="true">
                <span className="bar-wash" style={{ width: `${s * 100}%` }} />
                <span className="bar-rest" />
              </span>
              <span className="bar-val">
                {fmtUsd(m.usd_volume)}
                {s >= 0.01 && <strong> {fmtShare(s)} wash-like</strong>}
              </span>
            </span>
          </li>
        );
      })}
    </ol>
  );
}

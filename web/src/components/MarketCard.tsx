import { useEffect, useState } from "react";
import { Link } from "react-router";
import type { Bar, BarsResponse, MarketMoves, MarketSummary } from "../api";
import { fmtCount, fmtStatus, fmtUsd } from "../format";
import MarketPicture from "./MarketPicture";
import type { MarketWash } from "./WashTypes";

// A market as a card: its picture, its question, how much was traded, how it ended and what the
// detectors flagged. The facts come from three small requests per market.
export interface MarketFacts {
  bars?: Bar[];
  moves?: number;
  wash?: number;
}

export function useMarketFacts(items: MarketSummary[]): Record<string, MarketFacts> {
  const [facts, setFacts] = useState<Record<string, MarketFacts>>({});
  const ids = items.map((m) => m.id).join(",");
  useEffect(() => {
    setFacts({});
    if (!ids) return;
    const ctrl = new AbortController();
    // A failed request leaves its fact unknown; the card then simply does not mention it.
    const get = async <T,>(path: string): Promise<T | null> => {
      const r = await fetch(path, { signal: ctrl.signal }).catch(() => null);
      return r?.ok ? ((await r.json().catch(() => null)) as T | null) : null;
    };
    ids.split(",").forEach(async (id) => {
      const [b, m, w] = await Promise.all([get<BarsResponse>(`/api/markets/${id}/bars?interval=1h`), get<MarketMoves>(`/api/markets/${id}/moves`), get<MarketWash>(`/api/markets/${id}/wash`)]);
      if (ctrl.signal.aborted) return;
      setFacts((f) => ({ ...f, [id]: { bars: b?.bars, moves: m?.moves.length, wash: w?.available ? (w.wash_share ?? 0) : undefined } }));
    });
    return () => ctrl.abort();
  }, [ids]);
  return facts;
}

export const mostlyWash = (f: MarketFacts | undefined) => (f?.wash ?? 0) > 0.5;

function flagged(f: MarketFacts | undefined): { dot: string; text: string } {
  if (!f || (f.moves === undefined && f.wash === undefined)) return { dot: "", text: " " };
  if (mostlyWash(f)) return { dot: "wash", text: `${(f.wash! * 100).toFixed(0)}% wash-like volume` };
  if (f.moves) return { dot: "move", text: `${fmtCount(f.moves)} price ${f.moves === 1 ? "move" : "moves"}` };
  return { dot: "", text: "Nothing flagged" };
}

export default function MarketCard({ market: m, facts }: { market: MarketSummary; facts: MarketFacts | undefined }) {
  const flag = flagged(facts);
  return (
    <Link className="card market-card" to={`/markets/${m.id}`}>
      <span className="banner">
        <MarketPicture bars={facts?.bars} wash={mostlyWash(facts)} />
      </span>
      <span className="market-card-body">
        <span className="market-card-q">{m.question}</span>
        <span className="market-card-row">
          <strong>{fmtUsd(m.usd_volume)}</strong>
          <span>
            {m.winner ? (
              <>
                Resolved <b className={m.winner === "Yes" ? "yes" : m.winner === "No" ? "no" : ""}>{m.winner}</b>
              </>
            ) : (
              fmtStatus(m)
            )}
          </span>
        </span>
        <span className="market-card-flag">
          <i className={`dot ${flag.dot}`} />
          {flag.text}
        </span>
      </span>
    </Link>
  );
}

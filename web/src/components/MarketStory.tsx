import { useMemo } from "react";
import { Link } from "react-router";
import type { BarsResponse, MarketMoves, MarketSummary, MarketUnusual, Move } from "../api";
import { fmtCents, fmtPp, fmtUtc } from "../format";
import { useApi } from "../useApi";
import { Frame } from "./eval/charts";

// The lead figure: one real market as the detectors see it. Numbered markers are price moves, dots
// are the highest-scored unusual orders; the list beside the chart says each in words. It teaches
// what the whole project looks at before any statistics appear.
const MAX_MOVES = 4;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const day = (ts: number) => {
  const d = new Date(ts * 1000);
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
};

const MEANING: Record<Move["kind"], string> = {
  information: "The change lasted.",
  reverted: "The price then went back.",
  resolution: "The question was being answered.",
};

export default function MarketStory({ market }: { market: MarketSummary }) {
  const bars = useApi<BarsResponse>(`/api/markets/${market.id}/bars?interval=1h`);
  const moves = useApi<MarketMoves>(`/api/markets/${market.id}/moves`);
  const unusual = useApi<MarketUnusual>(`/api/markets/${market.id}/unusual-trades?model=a&min_usd=100&limit=25`);

  const shown = useMemo(
    () =>
      [...(moves.data?.moves ?? [])]
        .sort((a, b) => Math.abs(b.delta_pp) - Math.abs(a.delta_pp))
        .slice(0, MAX_MOVES)
        .sort((a, b) => a.start_ts - b.start_ts),
    [moves.data],
  );
  const pts = bars.data?.bars ?? [];
  if (bars.error) return <p className="state error">Could not load the chart: {bars.error}</p>;
  if (pts.length < 2) return <p className="state">{bars.loading ? "Loading chart…" : "No price history for this market."}</p>;

  const t0 = pts[0].t;
  const t1 = pts[pts.length - 1].t;
  const maxVol = Math.max(...pts.map((b) => b.usd_volume), 1);
  const at = (ts: number) => pts.reduce((best, b) => (b.t <= ts ? b : best), pts[0]);
  const dots = [...new Map((unusual.data?.orders ?? []).map((o) => [Math.floor(o.ts / 3600), o])).values()];
  const top = 14;
  const volH = 46;
  const bottom = 26;
  const height = (w: number) => (w < 560 ? 300 : 400);

  const all = unusual.data?.orders ?? [];
  const bySize = all.filter((o) => o.reasons.some((r) => r.includes("typical order"))).length > all.length / 2;
  return (
    <div className="story">
      <Frame
        title={`YES price of "${market.question}"`}
        desc={`From ${fmtCents(pts[0].close)} on ${day(t0)} to ${fmtCents(pts[pts.length - 1].close)} on ${day(t1)}. ${shown.length} price moves are marked.`}
        height={height}
      >
        {(w) => {
          const h = height(w);
          const left = 40;
          const right = 14;
          const floor = h - bottom - volH - 12;
          const x = (t: number) => left + ((t - t0) / (t1 - t0 || 1)) * (w - left - right);
          const y = (p: number) => top + (1 - p) * (floor - top);
          const ticks = Array.from({ length: w < 560 ? 4 : 7 }, (_, i, all = w < 560 ? 4 : 7) => t0 + ((t1 - t0) * (i + 0.5)) / all);
          return (
            <>
              {[0, 0.25, 0.5, 0.75, 1].map((p) => (
                <g key={p}>
                  <line x1={left} x2={w - right} y1={y(p)} y2={y(p)} className={p === 0 ? "axis" : "grid"} />
                  <text x={left - 8} y={y(p) + 4} className="tick" textAnchor="end">
                    {p * 100}¢
                  </text>
                </g>
              ))}
              {pts.map((b) => {
                const bh = (b.usd_volume / maxVol) * volH;
                return <line key={b.t} x1={x(b.t)} x2={x(b.t)} y1={h - bottom} y2={h - bottom - bh} stroke="var(--faint)" strokeWidth={Math.max(0.6, ((w - left - right) / pts.length) * 0.7)} />;
              })}
              <text x={left} y={h - bottom - volH + 6} className="tick">
                USD traded per hour
              </text>
              {ticks.map((t) => (
                <text key={t} x={x(t)} y={h - 6} className="tick" textAnchor="middle">
                  {day(t)}
                </text>
              ))}
              <polyline points={pts.map((b) => `${x(b.t).toFixed(1)},${y(b.close).toFixed(1)}`).join(" ")} fill="none" stroke="var(--text)" strokeWidth="2" strokeLinejoin="round" />
              {dots.map((o) => (
                <circle key={`${o.block_number}-${o.log_index}`} cx={x(o.ts)} cy={y(at(o.ts).close)} r="4" fill="var(--bg)" stroke="var(--text)" strokeWidth="1.5" data-tip={`Unusual order, ${fmtUtc(o.ts)}: ${o.reasons[0] ?? "no single standout"}`} />
              ))}
              {shown.map((m, i) => {
                const mx = x(m.start_ts);
                const my = y(m.p_before);
                const ly = Math.min(my + 54, floor - 12);
                return (
                  <g key={m.move_id} data-tip={`${fmtUtc(m.start_ts)}: ${fmtPp(m.delta_pp)}`}>
                    <line x1={mx} x2={mx} y1={my + 2} y2={ly - 12} stroke="var(--text)" />
                    <circle cx={mx} cy={ly} r="12" fill="var(--text)" />
                    <text x={mx} y={ly + 4.5} textAnchor="middle" style={{ fill: "var(--bg)", fontWeight: 600 }}>
                      {i + 1}
                    </text>
                  </g>
                );
              })}
            </>
          );
        }}
      </Frame>
      <ol className="story-key">
        {shown.map((m, i) => (
          <li key={m.move_id}>
            <span className="story-n">{i + 1}</span>
            <div>
              <Link to={`/moves/${m.move_id}`}>
                {m.direction === "up" ? "A jump" : "A drop"} of {Math.abs(m.delta_pp).toFixed(0)} points
              </Link>
              <p>
                {day(m.start_ts)}, {fmtCents(m.p_before)} to {fmtCents(m.p_end)}. {MEANING[m.kind]}
              </p>
            </div>
          </li>
        ))}
        {dots.length > 0 && (
          <li>
            <span className="story-n dot" />
            <div>
              <Link to={`/markets/${market.id}`}>Unusual orders</Link>
              <p>The {unusual.data!.orders.length} orders here that look least like the rest{bySize ? ", mostly for their size" : ""}. Orders in the same hour share a dot.</p>
            </div>
          </li>
        )}
      </ol>
    </div>
  );
}

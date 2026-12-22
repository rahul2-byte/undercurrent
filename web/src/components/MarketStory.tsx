import { memo, useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { Link } from "react-router";
import type { Bar, BarsResponse, MarketMoves, MarketSummary, Move } from "../api";
import { fmtCents, fmtCount, fmtDayMonth, fmtUsd, fmtUtc } from "../format";
import { useApi } from "../useApi";
import { BoatShape } from "./Boat";
import MarketPicture from "./MarketPicture";

// The lead figure: one real market as the project sees it. The line is the price of Yes, the ground
// is the money traded, and each marker is a price move the detector found. The boat rides the price
// and reads out the hour under the pointer (or the arrow keys). The line breaks where the source
// has no trades, instead of drawing a price nobody paid.
const GAP_S = 7200;
const MAX_MOVES = 3;
const MEANING: Record<Move["kind"], string> = { information: "Lasted", reverted: "Fell back afterwards", resolution: "The answer came in" };

interface Scale {
  w: number;
  h: number;
  x: (t: number) => number;
  y: (p: number) => number;
  floor: number;
  right: number;
  ground: number;
}

const Drawing = memo(function Drawing({ pts, moves, s }: { pts: Bar[]; moves: Move[]; s: Scale }) {
  const { w, h, x, y, floor, right, ground } = s;
  const runs: Bar[][] = [[]];
  pts.forEach((b, i) => {
    if (i && b.t - pts[i - 1].t > GAP_S) runs.push([]);
    runs[runs.length - 1].push(b);
  });
  const max = Math.max(...pts.map((b) => b.usd_volume), 1);
  const nTicks = w < 520 ? 3 : 5;
  const t0 = pts[0].t;
  const span = pts[pts.length - 1].t - t0;
  const ticks = Array.from({ length: nTicks }, (_, i) => Math.ceil((t0 + (span * i) / nTicks) / 86400) * 86400);
  return (
    <>
      {[0, 0.25, 0.5, 0.75, 1]
        .filter((p) => y(p) <= floor - ground)
        .map((p) => (
          <g key={p}>
            <line x1={0} x2={w - right} y1={y(p)} y2={y(p)} className="grid" />
            <text x={w} y={y(p) + 4} className="tick" textAnchor="end">
              {p * 100}¢
            </text>
          </g>
        ))}
      {runs
        .filter((r) => r.length > 1)
        .map((r) => {
          const line = r.map((b) => `${x(b.t).toFixed(1)} ${y(b.close).toFixed(1)}`).join("L");
          const usd = r.map((b, i) => {
            const near = r.slice(Math.max(0, i - 3), i + 4);
            const mean = near.reduce((a, c) => a + c.usd_volume, 0) / near.length;
            return `L${x(b.t).toFixed(1)} ${(floor - Math.sqrt(mean / max) * ground).toFixed(1)}`;
          });
          const a = x(r[0].t);
          const b = x(r[r.length - 1].t);
          return (
            <g key={r[0].t}>
              <path className="w1" d={`M${a} ${floor}L${line}L${b} ${floor}Z`} />
              <path className="w2" d={`M${a} ${floor}${usd.join("")}L${b} ${floor}Z`} />
              <path className="price-line" d={`M${line}`} />
            </g>
          );
        })}
      {ticks.map((t) => (
        <text key={t} x={x(t)} y={h - 4} className="tick">
          {fmtDayMonth(t)}
        </text>
      ))}
      {moves.map((m) => {
        const mx = x(m.start_ts);
        const my = y(m.p_end);
        const side = mx > w * 0.45 ? -1 : 1;
        return (
          <g key={m.move_id}>
            <line x1={mx} x2={mx} y1={my} y2={y(m.p_before)} className="move-stem" />
            <circle cx={mx} cy={my} r="6" className="move-ring" />
            <text x={mx + side * 12} y={my + 1} textAnchor={side < 0 ? "end" : "start"} className="note strong">
              {fmtDayMonth(m.start_ts)}: {fmtCents(m.p_before)} to {fmtCents(m.p_end)}
            </text>
            <text x={mx + side * 12} y={my + 18} textAnchor={side < 0 ? "end" : "start"} className="note">
              {MEANING[m.kind]}
            </text>
          </g>
        );
      })}
    </>
  );
});

function PriceSea({ pts, moves, label }: { pts: Bar[]; moves: Move[]; label: string }) {
  const host = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(0);
  const [at, setAt] = useState<number | null>(null);
  useEffect(() => {
    if (!host.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.round(e.contentRect.width)));
    ro.observe(host.current);
    return () => ro.disconnect();
  }, []);

  const s = useMemo<Scale | null>(() => {
    if (!w) return null;
    const h = w < 520 ? 270 : 350;
    const top = 40;
    const right = 42;
    const floor = h - 26;
    const ground = w < 520 ? 34 : 50;
    const lo = Math.max(0, Math.min(...pts.map((b) => b.close)) - 0.03);
    const t0 = pts[0].t;
    const span = pts[pts.length - 1].t - t0 || 1;
    return { w, h, right, floor, ground, x: (t) => ((t - t0) / span) * (w - right), y: (p) => top + ((1 - p) / (1 - lo || 1)) * (floor - ground - top) };
  }, [pts, w]);

  // At rest the boat waits where the line is calm and no label is in its way.
  const rest = Math.floor(pts.length * 0.44);
  const i = at ?? rest;
  const b = pts[i];
  const move = (e: PointerEvent) => {
    if (!s || !host.current) return;
    const px = e.clientX - host.current.getBoundingClientRect().left;
    let best = 0;
    for (let k = 1; k < pts.length; k++) if (Math.abs(s.x(pts[k].t) - px) < Math.abs(s.x(pts[best].t) - px)) best = k;
    setAt(best);
  };
  const key = (e: KeyboardEvent) => {
    const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!d) return;
    e.preventDefault();
    setAt(Math.max(0, Math.min(pts.length - 1, i + d * (e.shiftKey ? 24 : 6))));
  };
  const l = pts[Math.max(0, i - 5)];
  const r = pts[Math.min(pts.length - 1, i + 5)];
  const tilt = s ? Math.max(-20, Math.min(20, (Math.atan2(s.y(r.close) - s.y(l.close), s.x(r.t) - s.x(l.t)) * 180) / Math.PI / 2)) : 0;
  const words = `${fmtDayMonth(b.t)}, ${fmtUtc(b.t).slice(11, 16)}: ${fmtCents(b.close)}, ${fmtUsd(b.usd_volume)} traded that hour`;
  return (
    <div
      ref={host}
      className="plot sea"
      tabIndex={0}
      role="slider"
      aria-label={`${label}. Arrow keys move through time.`}
      aria-valuemin={0}
      aria-valuemax={pts.length - 1}
      aria-valuenow={i}
      aria-valuetext={words}
      onPointerMove={move}
      onPointerDown={move}
      onPointerLeave={() => setAt(null)}
      onKeyDown={key}
      onBlur={() => setAt(null)}
      style={{ minHeight: 270 }}
    >
      {s && (
        <svg width={w} height={s.h} viewBox={`0 0 ${w} ${s.h}`} aria-hidden="true">
          <Drawing pts={pts} moves={moves} s={s} />
          <g className={`rider${at === null ? " resting" : ""}`} style={{ transform: `translate(${s.x(b.t)}px, ${s.y(b.close)}px) rotate(${tilt}deg) scale(${w < 520 ? 0.6 : 0.72})` }}>
            <BoatShape />
          </g>
        </svg>
      )}
      {s && at !== null && (
        <div className="plot-tip" style={{ left: Math.max(150, Math.min(w - 150, s.x(b.t))), top: 24 }}>
          {words}
        </div>
      )}
    </div>
  );
}

export default function MarketStory({ market }: { market: MarketSummary }) {
  const bars = useApi<BarsResponse>(`/api/markets/${market.id}/bars?interval=1h`);
  const found = useApi<MarketMoves>(`/api/markets/${market.id}/moves`);
  const moves = useMemo(() => [...(found.data?.moves ?? [])].sort((a, b) => Math.abs(b.delta_pp) - Math.abs(a.delta_pp)).slice(0, MAX_MOVES), [found.data]);
  const pts = bars.data?.bars ?? [];
  return (
    <div className="card story">
      <div className="story-head">
        <div className="thumb">
          <MarketPicture bars={bars.data?.bars} detail={24} w={48} h={48} />
        </div>
        <div>
          <Link to={`/markets/${market.id}`}>{market.question}</Link>
          <p>
            {fmtUsd(market.usd_volume)} traded by {fmtCount(market.n_unique_wallets)} wallets
          </p>
        </div>
        {market.winner && (
          <span className={`answer ${market.winner === "Yes" ? "yes" : market.winner === "No" ? "no" : "so-so"}`}>
            <span className="wide-only">Resolved </span>
            {market.winner}
          </span>
        )}
      </div>
      {bars.error && <p className="state error">Could not load the chart: {bars.error}</p>}
      {!bars.error && pts.length < 2 && <div className="sea-wait" />}
      {pts.length > 1 && <PriceSea pts={pts} moves={moves} label={`Price of Yes over time, with ${moves.length} price moves marked`} />}
      <ul className="key">
        <li>
          <i className="line" /> Price of Yes
        </li>
        <li>
          <i className="ground" /> Money traded, compressed scale
        </li>
        <li>Gaps: no trades in the source data</li>
      </ul>
    </div>
  );
}

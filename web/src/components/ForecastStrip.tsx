import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import type { Move } from "../api";
import { fmtDayMonth, fmtUtc } from "../format";
import { useApi } from "../useApi";
import { KIND_WORDS } from "./MoveBits";
import { TableWrap } from "./Page";

// "Is a price move coming?" for one market: the chance the model gave at the time (the blue line),
// and the arrows where a move then started. It has its own time axis, not the price chart's: the
// forecast only exists for trades after the model's correction period, and the price chart leaves
// out hours without trades. A market without a forecast shows nothing at all.

interface Point {
  ts: number;
  p: number;
  happened: boolean | null;
}
interface Forecast {
  points: Point[];
  bins: { lo: number; share: number | null }[];
  top_bin_sports_share: number | null;
  resolution_share: number | null;
}

const MIN_POINTS = 5; // fewer is not a line
const HORIZON = 6 * 3600;
const DAY = 86_400;
const RECENT = 2 * DAY;
const GAP = 3 * 3600; // the line breaks where no order was sampled for this long
const SIZES = [300, 600, 900, 1800, 3600, 2 * 3600, 3 * 3600, 6 * 3600];
const TICKS = [3600, 3 * 3600, 6 * 3600, 12 * 3600, DAY, 2 * DAY, 4 * DAY, 7 * DAY];
const TOP = 22;
const PLOT = 120;
const RIGHT = 42;
const ARROW = { up: "M6 1 L11 8 H7.5 V11 H4.5 V8 H1 Z", down: "M6 11 L11 4 H7.5 V1 H4.5 V4 H1 Z" };

const hhmm = (t: number) => fmtUtc(t).slice(11);
const stamp = (t: number) => `${fmtDayMonth(t)}, ${hhmm(t)}`;
const pct = (p: number) => `${Math.round(p * 100)}%`;
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
const mean = (ps: Point[]) => ps.reduce((a, b) => a + b.p, 0) / ps.length;

/** Points averaged into steps of `size` seconds, so that a long market stays a calm line. */
function steps(points: Point[], size: number) {
  const groups: Point[][] = [];
  let key = NaN;
  for (const q of points) {
    const k = Math.floor(q.ts / size);
    if (k !== key) groups.push([]);
    key = k;
    groups[groups.length - 1].push(q);
  }
  return groups.map((g) => ({ t: g.reduce((a, b) => a + b.ts, 0) / g.length, p: mean(g), from: g[0].ts, to: g[g.length - 1].ts, points: g }));
}

function outcome(ps: Point[]): string {
  const known = ps.filter((q) => q.happened !== null);
  if (!known.length) return "Outcome not counted (during a move, or too close to the end of the data)";
  const hit = known.filter((q) => q.happened).length;
  if (!hit) return "No move started within 6 hours";
  return hit === known.length ? "A move started within 6 hours" : "A move started within 6 hours of some of these";
}

/** One sentence on the latest stretch: how high the chance mostly was, and what followed. */
function reading(points: Point[], moves: Move[]): string {
  const first = points[0].ts;
  const last = points[points.length - 1].ts;
  const from = Math.max(first, last - RECENT);
  const recent = points.filter((q) => q.ts >= from);
  const share = recent.filter((q) => q.p >= 0.5).length / recent.length;
  const n = moves.filter((m) => m.start_ts >= from && m.start_ts <= last + HORIZON).length;
  const period =
    last - first > RECENT
      ? `the last two days of trading shown (${fmtDayMonth(from)} to ${fmtDayMonth(last)})`
      : `the stretch shown (${stamp(first)} to ${stamp(last)})`;
  const followed = n ? `${plural(n, "price move")} started then` : "no price move started";
  if (share === 0) return `At no point in ${period} did it give a move even odds; ${n ? `${followed} all the same` : followed}.`;
  const much = share > 0.65 ? "For most of" : share > 0.35 ? "For about half of" : "For a smaller part of";
  return `${much} ${period} it gave a move better than even odds; ${followed}.`;
}

export default function ForecastStrip({ marketId, moves, onMoveClick }: { marketId: string; moves: Move[]; onMoveClick: (id: string) => void }) {
  const { data } = useApi<Forecast>(`/api/markets/${marketId}/forecast`);
  if (!data || data.points.length < MIN_POINTS) return null;
  const points = data.points;
  const shown = moves.filter((m) => m.start_ts >= points[0].ts && m.start_ts <= points[points.length - 1].ts + HORIZON);
  const top = data.bins[data.bins.length - 1];
  const sports = data.top_bin_sports_share;
  return (
    <section className="forecast" aria-labelledby="forecast-title">
      <h2 id="forecast-title">Chance of a move in the next 6 hours</h2>
      <p className="forecast-read">{reading(points, shown)}</p>
      <Strip points={points} moves={shown} onMoveClick={onMoveClick} />
      <p className="legend">
        <span>
          <i className="fc-key line" /> Chance the model gave at the time
        </span>
        <span>
          <i className="fc-key even" /> Even odds
        </span>
        {shown.length > 0 && (
          <span>
            <svg className="arrow" width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
              <path d={ARROW.up} />
            </svg>
            A price move started
          </span>
        )}
        <span className="muted">Only from 26 November, so its time axis differs from the price chart. UTC.</span>
      </p>
      <p className="forecast-catch">
        It says when a price may jump, not which way, and it is not a trading signal.
        {data.resolution_share !== null && ` Many of these moves are simply the market settling as it ends (${pct(data.resolution_share)} of them).`}
        {top?.share != null &&
          ` When it said 80% or more, a move did follow ${Math.round(top.share * 100)} times in 100${sports !== null && sports > 0.8 ? ", though nearly all such moments were in sports markets" : ""}.`}
      </p>
      <Numbers points={points} moves={shown} />
    </section>
  );
}

function Strip({ points, moves, onMoveClick }: { points: Point[]; moves: Move[]; onMoveClick: (id: string) => void }) {
  const host = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(0);
  const [at, setAt] = useState<number | null>(null);
  useEffect(() => {
    if (!host.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.round(e.contentRect.width)));
    ro.observe(host.current);
    return () => ro.disconnect();
  }, []);

  const t0 = points[0].ts;
  const t1 = Math.max(points[points.length - 1].ts, ...moves.map((m) => m.start_ts), t0 + 3600);
  const width = Math.max(w - RIGHT, 1);
  const x = (t: number) => 6 + ((t - t0) / (t1 - t0)) * (width - 12);
  const y = (p: number) => TOP + (1 - p) * PLOT;
  const floor = TOP + PLOT;
  const size = SIZES.find((s) => s >= (t1 - t0) / (width / 4)) ?? SIZES[SIZES.length - 1];
  const pts = steps(points, size);
  const runs: (typeof pts)[] = [];
  pts.forEach((b, i) => {
    if (!i || b.t - pts[i - 1].t > Math.max(GAP, 2.5 * size)) runs.push([]);
    runs[runs.length - 1].push(b);
  });
  const every = TICKS.find((s) => (t1 - t0) / s <= Math.max(2, width / 90)) ?? Math.ceil((t1 - t0) / DAY / (width / 90)) * DAY;
  const ticks: number[] = [];
  for (let t = Math.ceil(t0 / every) * every; t <= t1; t += every) ticks.push(t);

  const i = at === null ? null : Math.min(at, pts.length - 1);
  const b = i === null ? null : pts[i];
  const words = (q: (typeof pts)[number]) =>
    q.points.length === 1
      ? `${stamp(q.from)}: ${pct(q.p)} chance. ${outcome(q.points)}.`
      : `${stamp(q.from)} to ${hhmm(q.to)}: ${pct(q.p)} chance on average. ${outcome(q.points)}.`;
  const move = (e: PointerEvent) => {
    if (!host.current) return;
    const px = e.clientX - host.current.getBoundingClientRect().left;
    let best = 0;
    for (let k = 1; k < pts.length; k++) if (Math.abs(x(pts[k].t) - px) < Math.abs(x(pts[best].t) - px)) best = k;
    setAt(best);
  };
  const key = (e: KeyboardEvent) => {
    const from = i ?? pts.length - 1;
    const jump = e.shiftKey ? 10 : 1;
    const to = e.key === "ArrowRight" ? from + jump : e.key === "ArrowLeft" ? from - jump : e.key === "Home" ? 0 : e.key === "End" ? pts.length - 1 : null;
    if (to === null) return;
    e.preventDefault();
    setAt(Math.max(0, Math.min(pts.length - 1, to)));
  };
  return (
    <div
      ref={host}
      className="plot forecast-plot"
      tabIndex={0}
      role="slider"
      aria-label={`Chance of a price move within 6 hours, ${stamp(t0)} to ${stamp(t1)} UTC, with ${plural(moves.length, "move")} marked. Arrow keys move through time.`}
      aria-valuemin={0}
      aria-valuemax={pts.length - 1}
      aria-valuenow={i ?? pts.length - 1}
      aria-valuetext={words(b ?? pts[pts.length - 1])}
      onPointerMove={move}
      onPointerDown={move}
      onPointerLeave={() => setAt(null)}
      onKeyDown={key}
      onBlur={() => setAt(null)}
    >
      {w > 0 && (
        <svg width={w} height={floor + 22} viewBox={`0 0 ${w} ${floor + 22}`} aria-hidden="true">
          {[0, 0.5, 1].map((p) => (
            <g key={p}>
              <line x1={0} x2={width} y1={y(p)} y2={y(p)} className={p === 0.5 ? "refline" : p === 0 ? "axis" : "grid"} />
              <text x={w} y={y(p) + 4} className="tick" textAnchor="end">
                {p * 100}%
              </text>
            </g>
          ))}
          {runs.map((r) =>
            r.length === 1 ? (
              <circle key={r[0].t} cx={x(r[0].t)} cy={y(r[0].p)} r="2.5" className="fc-dot" />
            ) : (
              <g key={r[0].t}>
                <path className="fc-area" d={`M${x(r[0].t)} ${floor}${r.map((q) => `L${x(q.t).toFixed(1)} ${y(q.p).toFixed(1)}`).join("")}L${x(r[r.length - 1].t)} ${floor}Z`} />
                <path className="fc-line" d={`M${r.map((q) => `${x(q.t).toFixed(1)} ${y(q.p).toFixed(1)}`).join("L")}`} />
              </g>
            ),
          )}
          {ticks.map((t) => (
            <text key={t} x={x(t)} y={floor + 17} className="tick" textAnchor={x(t) < 24 ? "start" : x(t) > width - 24 ? "end" : "middle"}>
              {t % DAY === 0 ? fmtDayMonth(t) : hhmm(t)}
            </text>
          ))}
          {moves.map((m) => (
            <g key={m.move_id} className={`fc-move ${m.kind === "information" ? "lasting" : ""}`} onClick={() => onMoveClick(m.move_id)}>
              <title>{`${stamp(m.start_ts)}: price move ${m.direction}, ${KIND_WORDS[m.kind].toLowerCase()}`}</title>
              <line x1={x(m.start_ts)} x2={x(m.start_ts)} y1={15} y2={floor} />
              <rect x={x(m.start_ts) - 8} y={0} width={16} height={18} />
              <path transform={`translate(${x(m.start_ts) - 6} 2)`} d={ARROW[m.direction]} />
            </g>
          ))}
          {b && (
            <g className="fc-cursor">
              <line x1={x(b.t)} x2={x(b.t)} y1={TOP} y2={floor} />
              <circle cx={x(b.t)} cy={y(b.p)} r="4.5" />
            </g>
          )}
        </svg>
      )}
      {b && (
        <div className="plot-tip" style={{ left: Math.max(130, Math.min(w - 130, x(b.t))), top: TOP }}>
          {words(b)}
        </div>
      )}
    </div>
  );
}

/** The same picture in numbers: per day, or per hour when the stretch is short. */
function Numbers({ points, moves }: { points: Point[]; moves: Move[] }) {
  const size = points[points.length - 1].ts - points[0].ts > RECENT ? DAY : 3600;
  const rows = new Map<number, { points: Point[]; moves: number }>();
  const row = (t: number) => {
    const k = Math.floor(t / size) * size;
    if (!rows.has(k)) rows.set(k, { points: [], moves: 0 });
    return rows.get(k)!;
  };
  points.forEach((q) => row(q.ts).points.push(q));
  moves.forEach((m) => row(m.start_ts).moves++);
  return (
    <details className="forecast-numbers">
      <summary>The same in numbers</summary>
      <TableWrap label="Chance of a move over time">
        <table>
          <thead>
            <tr>
              <th>{size === DAY ? "Day (UTC)" : "Hour from (UTC)"}</th>
              <th className="num">Average chance</th>
              <th className="num">Highest</th>
              <th className="num">Moves started</th>
            </tr>
          </thead>
          <tbody>
            {[...rows]
              .sort((a, b) => a[0] - b[0])
              .map(([t, r]) => (
                <tr key={t}>
                  <td className="nowrap">{size === DAY ? fmtDayMonth(t) : stamp(t)}</td>
                  <td className="num">{r.points.length ? pct(mean(r.points)) : "no trades"}</td>
                  <td className="num">{r.points.length ? pct(Math.max(...r.points.map((q) => q.p))) : "no trades"}</td>
                  <td className="num">{r.moves}</td>
                </tr>
              ))}
          </tbody>
        </table>
      </TableWrap>
    </details>
  );
}

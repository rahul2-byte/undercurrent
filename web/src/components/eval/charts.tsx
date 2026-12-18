// Small accessible SVG charts for the Evaluation page. No chart library: each chart is a few
// dozen lines, takes plain rows, and copes with missing values (a null value draws no mark and
// the row says "n/a"). Palette: teal for our model, grey for baselines, amber for unusual /
// warning marks. Every chart has a title, a description (screen readers and tooltips) and axis labels.

import { useId } from "react";
import { NA } from "./evalutil";

export type Tone = "ours" | "base" | "dim" | "amber";

const FILL: Record<Tone, string> = {
  ours: "#4db6ac",
  base: "#6f7b86",
  dim: "#2d6e68",
  amber: "#e0a63c",
};
const GRID = "#232b32";
const AXIS = "#2f3943";
const TEXT = "#8e9aa5";
const INK = "#d9dfe4";
const FONT = '"IBM Plex Mono", ui-monospace, monospace';

const W = 560;

interface FrameProps {
  title: string;
  desc: string;
  height: number;
  children: React.ReactNode;
}

function Frame({ title, desc, height, children }: FrameProps) {
  const id = useId();
  return (
    <svg
      className="eval-svg"
      viewBox={`0 0 ${W} ${height}`}
      role="img"
      aria-labelledby={`${id}-t ${id}-d`}
      preserveAspectRatio="xMidYMid meet"
    >
      <title id={`${id}-t`}>{title}</title>
      <desc id={`${id}-d`}>{desc}</desc>
      {children}
    </svg>
  );
}

/** Round axis limits and tick marks to a 1/2/5 step so ticks read as 0.1, 0.2, 0.3 and include 0. */
export function niceAxis(min: number, max: number, forceLo?: number, forceHi?: number, target = 5) {
  const span = (forceHi ?? max) - (forceLo ?? min) || 1;
  const raw = span / target;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = ([1, 2, 2.5, 5, 10].map((m) => m * mag).find((c) => c >= raw) ?? 10 * mag) as number;
  const lo = forceLo ?? Math.floor(min / step + 1e-9) * step;
  const hi = forceHi ?? Math.ceil(max / step - 1e-9) * step;
  const out: number[] = [];
  for (let t = Math.ceil(lo / step - 1e-9); t * step <= hi + step * 1e-6; t++) out.push(Math.round(t * step * 1e9) / 1e9);
  return { lo, hi, ticks: out };
}

// ---------------------------------------------------------------------------------------------
// Dot-and-interval chart: one row per item, a dot at the value and a line for its 95% interval.

export interface DotRow {
  label: string;
  value: number | null;
  lo?: number | null;
  hi?: number | null;
  tone?: Tone;
}

interface DotProps {
  title: string;
  desc: string;
  rows: DotRow[];
  xLabel: string;
  fmt: (x: number) => string;
  /** vertical reference line, e.g. the base rate */
  ref?: { value: number | null; label: string };
  /** axis may start below zero (gaps, markouts) */
  allowNegative?: boolean;
  xMax?: number;
  xMin?: number;
}

export function DotIntervalChart({ title, desc, rows, xLabel, fmt, ref, allowNegative, xMax, xMin }: DotProps) {
  const left = 196;
  const right = 24;
  const top = 12;
  const rowH = 30;
  const bottom = 46;
  const h = top + rows.length * rowH + bottom;
  const vals: number[] = [];
  for (const r of rows) {
    for (const v of [r.value, r.lo, r.hi]) if (typeof v === "number") vals.push(v);
  }
  if (ref && typeof ref.value === "number") vals.push(ref.value);
  const dataMax = vals.length ? Math.max(...vals) : 1;
  const dataMin = vals.length ? Math.min(...vals) : 0;
  const ax = niceAxis(allowNegative ? Math.min(dataMin, 0) : (xMin ?? 0), Math.max(dataMax, 1e-9), xMin ?? (allowNegative ? undefined : 0), xMax, 4);
  const lo = ax.lo;
  const hi = ax.hi;
  const x = (v: number) => left + ((v - lo) / (hi - lo || 1)) * (W - left - right);
  const tk = ax.ticks;
  return (
    <Frame title={title} desc={desc} height={h}>
      {tk.map((t, i) => (
        <g key={i}>
          <line x1={x(t)} x2={x(t)} y1={top} y2={h - bottom} stroke={GRID} />
          <text x={x(t)} y={h - bottom + 14} fill={TEXT} fontSize="11" fontFamily={FONT} textAnchor="middle">
            {fmt(t)}
          </text>
        </g>
      ))}
      {lo < 0 && <line x1={x(0)} x2={x(0)} y1={top} y2={h - bottom} stroke={AXIS} strokeWidth="1.5" />}
      {ref && typeof ref.value === "number" && (
        <g>
          <line x1={x(ref.value)} x2={x(ref.value)} y1={top} y2={h - bottom} stroke={TEXT} strokeDasharray="4 3" />
          <text x={x(ref.value) + 4} y={top + 9} fill={TEXT} fontSize="10" fontFamily={FONT}>
            {ref.label}
          </text>
        </g>
      )}
      {rows.map((r, i) => {
        const y = top + i * rowH + rowH / 2;
        const c = FILL[r.tone ?? "ours"];
        const has = typeof r.value === "number";
        return (
          <g key={r.label}>
            <text x={left - 10} y={y + 4} fill={INK} fontSize="12" fontFamily="IBM Plex Sans, sans-serif" textAnchor="end">
              {r.label}
            </text>
            {has ? (
              <>
                {typeof r.lo === "number" && typeof r.hi === "number" && (
                  <g stroke={c} strokeWidth="2">
                    <line x1={x(r.lo)} x2={x(r.hi)} y1={y} y2={y} />
                    <line x1={x(r.lo)} x2={x(r.lo)} y1={y - 4} y2={y + 4} />
                    <line x1={x(r.hi)} x2={x(r.hi)} y1={y - 4} y2={y + 4} />
                  </g>
                )}
                <circle cx={x(r.value as number)} cy={y} r="4.5" fill={c}>
                  <title>
                    {r.label}: {fmt(r.value as number)}
                    {typeof r.lo === "number" && typeof r.hi === "number" ? ` (95% interval ${fmt(r.lo)} to ${fmt(r.hi)})` : ""}
                  </title>
                </circle>
              </>
            ) : (
              <text x={left + 6} y={y + 4} fill={TEXT} fontSize="11" fontFamily={FONT}>
                {NA}
              </text>
            )}
          </g>
        );
      })}
      <line x1={left} x2={W - right} y1={h - bottom} y2={h - bottom} stroke={AXIS} />
      <text x={(left + W - right) / 2} y={h - 6} fill={TEXT} fontSize="11" textAnchor="middle" fontFamily="IBM Plex Sans, sans-serif">
        {xLabel}
      </text>
    </Frame>
  );
}

// ---------------------------------------------------------------------------------------------
// Grouped columns: categories on x, up to three series per category, optional interval whiskers.

export interface Series {
  name: string;
  tone: Tone;
  values: (number | null)[];
  lo?: (number | null)[];
  hi?: (number | null)[];
}

interface ColsProps {
  title: string;
  desc: string;
  categories: string[];
  series: Series[];
  xLabel: string;
  yLabel: string;
  fmt: (x: number) => string;
  yMax?: number;
  /** allow negative values (markouts) */
  signed?: boolean;
}

export function GroupedColumns({ title, desc, categories, series, xLabel, yLabel, fmt, yMax, signed }: ColsProps) {
  const left = 56;
  const right = 12;
  const top = 26;
  const bottom = 56;
  const h = 290;
  const vals: number[] = [];
  for (const s of series) {
    for (const arr of [s.values, s.lo, s.hi]) for (const v of arr ?? []) if (typeof v === "number") vals.push(v);
  }
  const ay = niceAxis(signed ? Math.min(...vals, 0) : 0, Math.max(...vals, 1e-9), signed ? undefined : 0, yMax, 4);
  const hiV = ay.hi;
  const minV = ay.lo;
  const y = (v: number) => top + (1 - (v - minV) / (hiV - minV || 1)) * (h - top - bottom);
  const innerW = W - left - right;
  const band = innerW / Math.max(categories.length, 1);
  const barW = Math.min(34, (band * 0.8) / Math.max(series.length, 1));
  const tk = ay.ticks;
  return (
    <Frame title={title} desc={desc} height={h}>
      {tk.map((t, i) => (
        <g key={i}>
          <line x1={left} x2={W - right} y1={y(t)} y2={y(t)} stroke={GRID} />
          <text x={left - 6} y={y(t) + 4} fill={TEXT} fontSize="11" fontFamily={FONT} textAnchor="end">
            {fmt(t)}
          </text>
        </g>
      ))}
      <line x1={left} x2={W - right} y1={y(0)} y2={y(0)} stroke={AXIS} />
      <text
        transform={`translate(12 ${(top + h - bottom) / 2}) rotate(-90)`}
        fill={TEXT}
        fontSize="11"
        textAnchor="middle"
        fontFamily="IBM Plex Sans, sans-serif"
      >
        {yLabel}
      </text>
      {categories.map((cat, ci) => {
        const cx = left + band * ci + band / 2;
        return (
          <g key={cat}>
            {series.map((s, si) => {
              const v = s.values[ci];
              const bx = cx - (series.length * barW) / 2 + si * barW;
              const lo = s.lo?.[ci];
              const hi = s.hi?.[ci];
              if (typeof v !== "number") {
                return (
                  <text key={s.name} x={bx + barW / 2} y={y(0) - 4} fill={TEXT} fontSize="9" fontFamily={FONT} textAnchor="middle">
                    {NA}
                  </text>
                );
              }
              const y0 = y(0);
              const y1 = y(v);
              return (
                <g key={s.name}>
                  <rect x={bx + 1} y={Math.min(y0, y1)} width={barW - 2} height={Math.max(Math.abs(y1 - y0), 1)} fill={FILL[s.tone]}>
                    <title>
                      {cat}, {s.name}: {fmt(v)}
                      {typeof lo === "number" && typeof hi === "number" ? ` (95% interval ${fmt(lo)} to ${fmt(hi)})` : ""}
                    </title>
                  </rect>
                  {typeof lo === "number" && typeof hi === "number" && (
                    <g stroke={INK} strokeWidth="1.2">
                      <line x1={bx + barW / 2} x2={bx + barW / 2} y1={y(lo)} y2={y(hi)} />
                      <line x1={bx + barW / 2 - 3} x2={bx + barW / 2 + 3} y1={y(lo)} y2={y(lo)} />
                      <line x1={bx + barW / 2 - 3} x2={bx + barW / 2 + 3} y1={y(hi)} y2={y(hi)} />
                    </g>
                  )}
                </g>
              );
            })}
            <text x={cx} y={h - bottom + 15} fill={TEXT} fontSize="11" fontFamily={FONT} textAnchor="middle">
              {cat}
            </text>
          </g>
        );
      })}
      <text x={(left + W - right) / 2} y={h - bottom + 34} fill={TEXT} fontSize="11" textAnchor="middle" fontFamily="IBM Plex Sans, sans-serif">
        {xLabel}
      </text>
      <g fontSize="11" fontFamily="IBM Plex Sans, sans-serif">
        {series.map((s, i) => (
          <g key={s.name} transform={`translate(${left + i * 150} 8)`}>
            <rect width="10" height="10" y="-2" fill={FILL[s.tone]} />
            <text x="15" y="8" fill={INK}>
              {s.name}
            </text>
          </g>
        ))}
      </g>
    </Frame>
  );
}

// ---------------------------------------------------------------------------------------------
// Reliability plot: predicted vs observed rate per bin on log axes, with the diagonal.

export interface RelBin {
  pred: number;
  obs: number;
  n: number;
}

interface RelProps {
  title: string;
  desc: string;
  bins: RelBin[];
}

export function ReliabilityChart({ title, desc, bins }: RelProps) {
  const size = 300;
  const left = 54;
  const bottom = 46;
  const top = 12;
  const right = 20;
  const h = top + size + bottom;
  const w = W;
  // Square plotting area: both axes use the same log scale, so equal pixel scales keep the
  // perfect-calibration diagonal at 45 degrees.
  const plotW = Math.min(size, w - left - right - 8);
  const lo = Math.log10(1e-4);
  const hi = Math.log10(0.5);
  const px = (v: number) => left + ((Math.log10(Math.max(v, 1e-4)) - lo) / (hi - lo)) * plotW;
  const py = (v: number) => top + (1 - (Math.log10(Math.max(v, 1e-4)) - lo) / (hi - lo)) * size;
  const tk = [0.0001, 0.001, 0.01, 0.1];
  const lab = (v: number) => `${(v * 100).toFixed(v < 0.001 ? 2 : v < 0.01 ? 1 : 0)}%`;
  const maxN = bins.length ? Math.max(...bins.map((b) => b.n)) : 1;
  return (
    <Frame title={title} desc={desc} height={h}>
      {tk.map((t) => (
        <g key={t}>
          <line x1={left} x2={left + plotW} y1={py(t)} y2={py(t)} stroke={GRID} />
          <line x1={px(t)} x2={px(t)} y1={top} y2={top + size} stroke={GRID} />
          <text x={left - 6} y={py(t) + 4} fill={TEXT} fontSize="11" fontFamily={FONT} textAnchor="end">
            {lab(t)}
          </text>
          <text x={px(t)} y={top + size + 15} fill={TEXT} fontSize="11" fontFamily={FONT} textAnchor="middle">
            {lab(t)}
          </text>
        </g>
      ))}
      <rect x={left} y={top} width={plotW} height={size} fill="none" stroke={AXIS} />
      <line x1={px(1e-4)} y1={py(1e-4)} x2={px(0.5)} y2={py(0.5)} stroke={TEXT} strokeDasharray="4 3" />
      <text x={px(0.0003)} y={py(0.02)} fill={TEXT} fontSize="10" fontFamily={FONT}>
        dashed: perfect calibration
      </text>
      {bins.map((b, i) => (
        <circle key={i} cx={px(b.pred)} cy={py(b.obs)} r={3 + 5 * Math.sqrt(b.n / maxN)} fill={FILL.ours} fillOpacity="0.85">
          <title>
            predicted {(b.pred * 100).toFixed(2)}%, observed {(b.obs * 100).toFixed(2)}%, {b.n.toLocaleString("en-US")} orders
          </title>
        </circle>
      ))}
      <text x={left + plotW / 2} y={h - 6} fill={TEXT} fontSize="11" textAnchor="middle" fontFamily="IBM Plex Sans, sans-serif">
        Predicted probability (log scale)
      </text>
      <text
        transform={`translate(12 ${top + size / 2}) rotate(-90)`}
        fill={TEXT}
        fontSize="11"
        textAnchor="middle"
        fontFamily="IBM Plex Sans, sans-serif"
      >
        Observed rate (log scale)
      </text>
      <text x={left + plotW - 4} y={top + size - 8} fill={TEXT} fontSize="10" textAnchor="end" fontFamily="IBM Plex Sans, sans-serif">
        dot size = orders in bin
      </text>
    </Frame>
  );
}

// ---------------------------------------------------------------------------------------------

export function Figure({ caption, children }: { caption: string; children: React.ReactNode }) {
  return (
    <figure className="eval-fig">
      <figcaption>{caption}</figcaption>
      {children}
    </figure>
  );
}

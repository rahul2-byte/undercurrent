// Small accessible SVG charts. No chart library: each chart is a few dozen
// lines, takes plain rows, and copes with missing values (a null draws no mark and says "n/a").
//
// One visual code for the whole site:
//   blue       = what this project built
//   grey       = the simple alternative it is compared with
//   light blue = a variant of ours (an ablation, a stricter or looser setting)
//   amber      = look-alikes and wash-like volume: things to be careful about
// Every row also carries its label and value in words, so no meaning rests on colour alone.
//
// Charts are drawn at their real pixel width (measured), not scaled, so text stays readable on a
// phone, and long axis labels break into lines. Hovering or focusing a mark shows its exact value; tables below hold every number.

import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { NA } from "./evalutil";

export type Tone = "ours" | "base" | "dim" | "wash";

/** Fill and outline for a mark of each tone. */
const PAINT: Record<Tone, { fill: string; stroke: string }> = {
  ours: { fill: "var(--blue)", stroke: "var(--blue)" },
  base: { fill: "var(--faint)", stroke: "var(--faint)" },
  dim: { fill: "var(--w2)", stroke: "var(--w3)" },
  wash: { fill: "var(--a3)", stroke: "var(--a3)" },
};

interface Tip {
  text: string;
  x: number;
  y: number;
}

/** Measured width and one tooltip fed by any mark with a data-tip attribute. */
export function Frame({ title, desc, height, children }: { title: string; desc: string; height: (w: number) => number; children: (w: number) => ReactNode }) {
  const id = useId();
  const host = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(0);
  const [tip, setTip] = useState<Tip | null>(null);

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setW(Math.round(e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const show = useCallback((target: EventTarget) => {
    const mark = target instanceof Element ? target.closest("[data-tip]") : null;
    const box = host.current?.getBoundingClientRect();
    if (!mark || !box) return setTip(null);
    const r = mark.getBoundingClientRect();
    const half = Math.min(130, box.width / 2);
    setTip({
      text: mark.getAttribute("data-tip") ?? "",
      x: Math.max(half, Math.min(r.left + r.width / 2 - box.left, box.width - half)),
      y: r.top - box.top,
    });
  }, []);

  // One tab stop per chart; the arrow keys then walk through its marks, showing what a hover shows.
  const at = useRef(-1);
  const step = (e: KeyboardEvent) => {
    const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    const marks = host.current?.querySelectorAll("[data-tip]");
    if (!d || !marks?.length) return;
    e.preventDefault();
    at.current = at.current < 0 ? (d > 0 ? 0 : marks.length - 1) : (at.current + d + marks.length) % marks.length;
    show(marks[at.current]);
  };

  const h = w ? height(w) : 0;
  return (
    <div ref={host} className="plot" onPointerOver={(e) => show(e.target)} onPointerLeave={() => setTip(null)} tabIndex={0} role="group" aria-label={`${title}. Left and right arrow keys step through the values.`} onKeyDown={step} onBlur={() => { at.current = -1; setTip(null); }}>
      {w > 0 && (
        <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} role="img" aria-labelledby={`${id}-t ${id}-d`}>
          <title id={`${id}-t`}>{title}</title>
          <desc id={`${id}-d`}>{desc}</desc>
          {children(w)}
        </svg>
      )}
      {tip && (
        <div className="plot-tip" style={{ left: tip.x, top: tip.y }} role="status">
          {tip.text}
        </div>
      )}
    </div>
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

const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const ci = (lo: number | null | undefined, hi: number | null | undefined, fmt: (x: number) => string) =>
  isNum(lo) && isNum(hi) ? ` (95% interval ${fmt(lo)} to ${fmt(hi)})` : "";

/** SVG text does not wrap, so long axis labels are broken into lines that fit the width. */
function wrap(text: string, width: number): string[] {
  const max = Math.max(16, Math.floor(width / 6.2)); // 6.2px: an average 12px letter
  const lines: string[] = [];
  for (const word of text.split(" ")) {
    const last = lines.length - 1;
    if (last >= 0 && lines[last].length + word.length < max) lines[last] += ` ${word}`;
    else lines.push(word);
  }
  return lines;
}
const LINE = 15;

function AxisLabel({ lines, x, y, anchor = "start" }: { lines: string[]; x: number; y: number; anchor?: "start" | "middle" }) {
  return (
    <text x={x} y={y} className="axis-label" textAnchor={anchor}>
      {lines.map((l, i) => (
        <tspan key={l} x={x} dy={i ? LINE : 0}>
          {l}
        </tspan>
      ))}
    </text>
  );
}

// ---------------------------------------------------------------------------------------------
// Dot-and-interval chart: one row per item, a dot at the value, a line for its 95% interval, and
// the value printed at the right, so the chart can be read without hovering.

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
  const vals = rows.flatMap((r) => [r.value, r.lo, r.hi]).filter(isNum);
  if (ref && isNum(ref.value)) vals.push(ref.value);
  const dataMax = vals.length ? Math.max(...vals) : 1;
  const dataMin = vals.length ? Math.min(...vals) : 0;
  const top = ref ? 26 : 8;
  const right = 64;
  const narrow = (w: number) => w < 520;
  const rowH = (w: number) => (narrow(w) ? 46 : 34);
  const leftOf = (w: number) => (narrow(w) ? 4 : Math.min(260, Math.max(...rows.map((r) => r.label.length), 1) * 6.9 + 18));
  const labelOf = (w: number) => wrap(xLabel, narrow(w) ? w : w - leftOf(w));
  const bottomOf = (w: number) => 44 + (labelOf(w).length - 1) * LINE;
  return (
    <Frame title={title} desc={desc} height={(w) => top + rows.length * rowH(w) + bottomOf(w)}>
      {(w) => {
        const small = narrow(w);
        const rh = rowH(w);
        const left = leftOf(w);
        const label = labelOf(w);
        const bottom = bottomOf(w);
        const h = top + rows.length * rh + bottom;
        const ax = niceAxis(
          allowNegative ? Math.min(dataMin, 0) : (xMin ?? 0),
          Math.max(dataMax, 1e-9),
          xMin ?? (allowNegative ? undefined : 0),
          xMax,
          small ? 3 : 5,
        );
        const x = (v: number) => left + ((v - ax.lo) / (ax.hi - ax.lo || 1)) * (w - left - right);
        const refX = ref && isNum(ref.value) ? x(ref.value) : null;
        return (
          <>
            {ax.ticks.map((t) => (
              <g key={t}>
                <line x1={x(t)} x2={x(t)} y1={top} y2={h - bottom} className="grid" />
                <text x={x(t)} y={h - bottom + 16} className="tick" textAnchor={small && t === ax.lo ? "start" : "middle"}>
                  {fmt(t)}
                </text>
              </g>
            ))}
            {ax.lo < 0 && <line x1={x(0)} x2={x(0)} y1={top} y2={h - bottom} className="axis" />}
            {refX !== null && (
              <g>
                <line x1={refX} x2={refX} y1={top - 6} y2={h - bottom} className="refline" />
                <text x={refX} y={top - 12} className="note" textAnchor={refX < w * 0.2 ? "start" : refX > w * 0.8 ? "end" : "middle"}>
                  {ref!.label} {fmt(ref!.value as number)}
                </text>
              </g>
            )}
            {rows.map((r, i) => {
              const y = top + i * rh + (small ? 31 : rh / 2);
              const p = PAINT[r.tone ?? "ours"];
              const strong = (r.tone ?? "ours") === "ours";
              return (
                <g key={r.label} data-tip={isNum(r.value) ? `${r.label}: ${fmt(r.value)}${ci(r.lo, r.hi, fmt)}` : undefined}>
                  <rect x={0} y={top + i * rh} width={w} height={rh} fill="transparent" />
                  <text x={small ? left : left - 14} y={small ? y - 14 : y + 4} className={strong ? "row-label strong" : "row-label"} textAnchor={small ? "start" : "end"}>
                    {r.label}
                  </text>
                  {isNum(r.value) ? (
                    <>
                      {isNum(r.lo) && isNum(r.hi) && <line x1={x(r.lo)} x2={x(r.hi)} y1={y} y2={y} stroke={p.stroke} strokeWidth="2" />}
                      <circle cx={x(r.value)} cy={y} r="5.5" fill={p.fill} stroke={p.stroke} strokeWidth="1.75" />
                      <text x={w} y={y + 4} className={strong ? "val strong" : "val"} textAnchor="end">
                        {fmt(r.value)}
                      </text>
                    </>
                  ) : (
                    <text x={w} y={y + 4} className="val" textAnchor="end">
                      {NA}
                    </text>
                  )}
                </g>
              );
            })}
            <AxisLabel lines={label} x={small ? 0 : (left + w - right) / 2} y={h - 4 - (label.length - 1) * LINE} anchor={small ? "start" : "middle"} />
          </>
        );
      }}
    </Frame>
  );
}

// ---------------------------------------------------------------------------------------------
// Two methods over ordered steps (jump size): ours blue, the alternative grey and dashed,
// with exact values on hover and in the table.

export interface LineSeries {
  name: string;
  tone: "ours" | "base";
  values: (number | null)[];
  lo?: (number | null)[];
  hi?: (number | null)[];
}

interface LinesProps {
  title: string;
  desc: string;
  categories: string[];
  series: LineSeries[];
  xLabel: string;
  yLabel: string;
  fmt: (x: number) => string;
  yMax?: number;
}

export function StepLines({ title, desc, categories, series, xLabel, yLabel, fmt, yMax }: LinesProps) {
  const ay = niceAxis(0, Math.max(...series.flatMap((s) => s.values).filter(isNum), 1e-9), 0, yMax, 4);
  const left = 44;
  const right = 20;
  // On a phone the key takes its own row above the y label.
  const layout = (w: number) => {
    const small = w < 520;
    const label = wrap(xLabel, w - left);
    const top = small ? 52 : 34;
    const bottom = 50 + (label.length - 1) * LINE;
    return { small, label, top, bottom, h: (small ? 280 : 330) + (label.length - 1) * LINE };
  };
  return (
    <Frame title={title} desc={desc} height={(w) => layout(w).h}>
      {(w) => {
        const { small, label, top, bottom, h } = layout(w);
        const band = (w - left - right) / Math.max(categories.length, 1);
        const x = (i: number) => left + band * (i + 0.5);
        const y = (v: number) => top + (1 - v / (ay.hi || 1)) * (h - top - bottom);
        return (
          <>
            <text x={0} y={small ? 34 : 12} className="axis-label">
              {yLabel}
            </text>
            {ay.ticks.map((t) => (
              <g key={t}>
                <line x1={left} x2={w - right} y1={y(t)} y2={y(t)} className={t === 0 ? "axis" : "grid"} />
                <text x={left - 8} y={y(t) + 4} className="tick" textAnchor="end">
                  {fmt(t)}
                </text>
              </g>
            ))}
            {categories.map((c, i) => (
              <text key={c} x={x(i)} y={h - bottom + 18} className="tick" textAnchor="middle">
                {c}
              </text>
            ))}
            <AxisLabel lines={label} x={(left + w) / 2 - right / 2} y={h - 6 - (label.length - 1) * LINE} anchor="middle" />
            {[...series].reverse().map((s) => {
              const p = PAINT[s.tone];
              const pts = s.values.map((v, i) => (isNum(v) ? `${x(i)},${y(v)}` : null)).filter(Boolean);
              return (
                <g key={s.name}>
                  <polyline points={pts.join(" ")} fill="none" stroke={p.stroke} strokeWidth="2" strokeDasharray={s.tone === "base" ? "5 4" : undefined} strokeLinejoin="round" />
                  {s.values.map((v, i) =>
                    isNum(v) ? (
                      <g key={i} data-tip={`${s.name}, ${categories[i]}: ${fmt(v)}${ci(s.lo?.[i], s.hi?.[i], fmt)}`}>
                        <circle cx={x(i)} cy={y(v)} r="13" fill="transparent" />
                        {isNum(s.lo?.[i]) && isNum(s.hi?.[i]) && (
                          <line x1={x(i)} x2={x(i)} y1={y(s.lo![i] as number)} y2={y(s.hi![i] as number)} stroke={p.stroke} strokeWidth="2" />
                        )}
                        <circle cx={x(i)} cy={y(v)} r="5" fill={p.fill} stroke={p.stroke} strokeWidth="1.75" />
                      </g>
                    ) : null,
                  )}
                </g>
              );
            })}
            {/* The lines nearly meet at the right end, so they are named in a key above the plot. */}
            {series.map((s, i) => {
              const p = PAINT[s.tone];
              const kx = small ? i * 130 : w - right - (series.length - i) * 118;
              return (
                <g key={s.name}>
                  <line x1={kx} x2={kx + 22} y1={8} y2={8} stroke={p.stroke} strokeWidth="2" strokeDasharray={s.tone === "base" ? "5 4" : undefined} />
                  <circle cx={kx + 11} cy={8} r="4.5" fill={p.fill} stroke={p.stroke} strokeWidth="1.75" />
                  <text x={kx + 29} y={12} className={s.tone === "ours" ? "note strong" : "note"}>
                    {s.name}
                  </text>
                </g>
              );
            })}
          </>
        );
      }}
    </Frame>
  );
}

// ---------------------------------------------------------------------------------------------
// Signed columns around zero, one series. The columns in `emphasis` are strong, the rest light.

interface ColsProps {
  title: string;
  desc: string;
  categories: string[];
  values: (number | null)[];
  emphasis: number[];
  xLabel: string;
  yLabel: string;
  fmt: (x: number) => string;
  /** labels under the first and last column, e.g. "best in part 1" */
  ends?: [string, string];
}

export function SignedColumns({ title, desc, categories, values, emphasis, xLabel, yLabel, fmt, ends }: ColsProps) {
  const nums = values.filter(isNum);
  const bottom = ends ? 66 : 50;
  const ay = niceAxis(Math.min(...nums, 0), Math.max(...nums, 0.05), undefined, undefined, 4);
  const extra = (w: number) => (wrap(yLabel, w).length - 1) * LINE;
  const height = (w: number) => (w < 520 ? 280 : 330) + extra(w);
  return (
    <Frame title={title} desc={desc} height={height}>
      {(w) => {
        const top = 34 + extra(w);
        const h = height(w);
        const left = 44;
        const right = 8;
        const band = (w - left - right) / Math.max(categories.length, 1);
        const bw = Math.min(26, band * 0.62);
        const y = (v: number) => top + (1 - (v - ay.lo) / (ay.hi - ay.lo || 1)) * (h - top - bottom);
        return (
          <>
            <AxisLabel lines={wrap(yLabel, w)} x={0} y={12} />
            {ay.ticks.map((t) => (
              <g key={t}>
                <line x1={left} x2={w - right} y1={y(t)} y2={y(t)} className={t === 0 ? "axis strong" : "grid"} />
                <text x={left - 8} y={y(t) + 4} className="tick" textAnchor="end">
                  {fmt(t)}
                </text>
              </g>
            ))}
            {categories.map((c, i) => {
              const v = values[i];
              const cx = left + band * (i + 0.5);
              const on = emphasis.includes(i);
              const p = PAINT[on ? "ours" : "dim"];
              return (
                <g key={c} data-tip={isNum(v) ? `${xLabel} ${c}: ${fmt(v)}` : undefined}>
                  <rect x={cx - band / 2} y={top} width={band} height={h - top - bottom} fill="transparent" />
                  {isNum(v) && <rect x={cx - bw / 2} y={Math.min(y(0), y(v))} width={bw} height={Math.max(Math.abs(y(v) - y(0)), 1.5)} fill={p.fill} rx="1.5" />}
                  {isNum(v) && on && (
                    <text x={cx} y={v >= 0 ? y(v) - 7 : y(v) + 16} className="val strong" textAnchor="middle">
                      {fmt(v)}
                    </text>
                  )}
                  <text x={cx} y={h - bottom + 18} className="tick" textAnchor="middle">
                    {c}
                  </text>
                </g>
              );
            })}
            {ends && (
              <>
                <text x={left} y={h - bottom + 36} className="note">
                  {ends[0]}
                </text>
                <text x={w - right} y={h - bottom + 36} className="note" textAnchor="end">
                  {ends[1]}
                </text>
              </>
            )}
            <text x={(left + w - right) / 2} y={h - 6} className="axis-label" textAnchor="middle">
              {xLabel}
            </text>
          </>
        );
      }}
    </Frame>
  );
}

// ---------------------------------------------------------------------------------------------
// One total per row, split into the part a simple alternative explains (grey) and the rest (blue).
// Parts stack away from zero, negative ones to the left; the total is printed at the right.

export interface SplitRow {
  label: string;
  base: number | null;
  rest: number | null;
}

export function SplitBars({ title, desc, rows, keys, fmt }: { title: string; desc: string; rows: SplitRow[]; keys: [string, string]; fmt: (x: number) => string }) {
  const nums = rows.flatMap((r) => [r.base, r.rest]);
  const lo = Math.min(0, ...nums.filter(isNum));
  const hi = Math.max(1e-9, ...rows.map((r) => Math.max(r.base ?? 0, 0) + Math.max(r.rest ?? 0, 0)));
  const rh = 56;
  const top = (w: number) => (w < 420 ? 44 : 24);
  return (
    <Frame title={title} desc={desc} height={(w) => top(w) + rows.length * rh}>
      {(w) => {
        const x = (v: number) => 1 + ((v - lo) / (hi - lo)) * (w - 66);
        return (
          <>
            {keys.map((k, i) => {
              const p = PAINT[i === 0 ? "base" : "ours"];
              const kx = w < 420 ? 0 : i * 190;
              const ky = w < 420 ? 2 + i * 20 : 2;
              return (
                <g key={k}>
                  <rect x={kx + 1} y={ky} width={12} height={12} fill={p.fill} stroke={p.stroke} />
                  <text x={kx + 20} y={ky + 11} className="note">
                    {k}
                  </text>
                </g>
              );
            })}
            {rows.map((r, i) => {
              const y = top(w) + i * rh;
              const ok = isNum(r.base) && isNum(r.rest);
              const total = ok ? r.base! + r.rest! : null;
              let right = 0;
              let left = 0;
              return (
                <g key={r.label} data-tip={ok ? `${r.label}: ${fmt(total!)} = ${keys[0].toLowerCase()} ${fmt(r.base!)}, ${keys[1].toLowerCase()} ${fmt(r.rest!)}` : undefined}>
                  <rect x={0} y={y} width={w} height={rh} fill="transparent" />
                  <text x={0} y={y + 18} className="row-label">
                    {r.label}
                  </text>
                  {ok &&
                    [r.base!, r.rest!].map((v, j) => {
                      const from = v >= 0 ? right : left + v;
                      if (v >= 0) right += v;
                      else left += v;
                      const p = PAINT[j === 0 ? "base" : "ours"];
                      return <rect key={j} x={x(from)} y={y + 27} width={Math.max(x(from + Math.abs(v)) - x(from), 1.5)} height={16} fill={p.fill} stroke={p.stroke} />;
                    })}
                  <line x1={x(0)} x2={x(0)} y1={y + 23} y2={y + 47} className="axis" />
                  <text x={w} y={y + 40} className="val strong" textAnchor="end">
                    {total === null ? NA : fmt(total)}
                  </text>
                </g>
              );
            })}
          </>
        );
      }}
    </Frame>
  );
}

// ---------------------------------------------------------------------------------------------
// Horizontal bars with the value at the tip. For a few plain magnitudes on one scale.

export interface BarRow {
  label: string;
  value: number | null;
  tone?: Tone;
  note?: string;
}

export function Bars({ title, desc, rows, fmt, max }: { title: string; desc: string; rows: BarRow[]; fmt: (x: number) => string; max?: number }) {
  const top = Math.max(...rows.map((r) => r.value ?? 0), max ?? 0, 1e-9);
  const rh = 50;
  return (
    <Frame title={title} desc={desc} height={() => rows.length * rh}>
      {(w) => (
        <>
          {rows.map((r, i) => {
            const p = PAINT[r.tone ?? "ours"];
            const full = w - 76;
            const len = isNum(r.value) ? Math.max((r.value / top) * full, 2) : 0;
            const y = i * rh;
            return (
              <g key={r.label} data-tip={isNum(r.value) ? `${r.label}: ${fmt(r.value)}${r.note ? ` (${r.note})` : ""}` : undefined}>
                <rect x={0} y={y} width={w} height={rh} fill="transparent" />
                <text x={0} y={y + 14} className={(r.tone ?? "ours") === "ours" ? "row-label strong" : "row-label"}>
                  {r.label}
                </text>
                {isNum(r.value) && <rect x={0.75} y={y + 21} width={len} height={16} fill={p.fill} stroke={p.stroke} strokeWidth="1.5" />}
                <text x={len + 10} y={y + 34} className="val strong">
                  {isNum(r.value) ? fmt(r.value) : NA}
                </text>
              </g>
            );
          })}
        </>
      )}
    </Frame>
  );
}

// ---------------------------------------------------------------------------------------------
// Counting chart: one mark per thing ("false alarms in 100 market-days"), so a rate can be seen
// instead of read. A fraction draws a partly filled last mark.

export interface CountRow {
  label: string;
  value: number | null;
  tone: Tone;
  fmt?: string;
}

export function UnitRows({ title, desc, rows }: { title: string; desc: string; rows: CountRow[] }) {
  const size = 9;
  const step = 13;
  const perRow = (w: number) => Math.max(10, Math.floor(w / step / 5) * 5);
  const lines = (w: number, v: number | null) => Math.max(1, Math.ceil(Math.ceil(v ?? 0) / perRow(w)));
  const blockH = (w: number, v: number | null) => 26 + lines(w, v) * step + 16;
  return (
    <Frame title={title} desc={desc} height={(w) => rows.reduce((a, r) => a + blockH(w, r.value), 0)}>
      {(w) => {
        let y = 0;
        return rows.map((r) => {
          const y0 = y;
          y += blockH(w, r.value);
          const p = PAINT[r.tone];
          const v = r.value ?? 0;
          const n = perRow(w);
          return (
            <g key={r.label}>
              <text x={0} y={y0 + 14} className={r.tone === "ours" ? "row-label strong" : "row-label"}>
                {r.label}
                <tspan dx="8" className="val strong">
                  {r.value === null ? NA : (r.fmt ?? String(Math.round(v)))}
                </tspan>
              </text>
              {Array.from({ length: Math.ceil(v) }, (_, i) => {
                const part = Math.min(1, v - i);
                return (
                  <rect
                    key={i}
                    x={(i % n) * step + 0.75}
                    y={y0 + 26 + Math.floor(i / n) * step}
                    width={Math.max(size * part, 1.5)}
                    height={size}
                    fill={p.fill}
                    stroke={p.stroke}
                    strokeWidth="1.25"
                  />
                );
              })}
            </g>
          );
        });
      }}
    </Frame>
  );
}

// ---------------------------------------------------------------------------------------------
// A hundred squares, one per percent. For "out of 100 moves, 9 have a matching headline".

export interface Part {
  label: string;
  share: number | null;
  tone: Tone;
}

export function Hundred({ title, desc, parts }: { title: string; desc: string; parts: Part[] }) {
  // Largest-remainder rounding, so the squares always add up to 100.
  const raw = parts.map((p) => (p.share ?? 0) * 100);
  const whole = raw.map(Math.floor);
  const order = raw.map((v, i) => [v - whole[i], i] as const).sort((a, b) => b[0] - a[0]);
  const total = Math.round(raw.reduce((a, b) => a + b, 0));
  for (let k = 0; whole.reduce((a, b) => a + b, 0) < total && k < order.length; k++) whole[order[k][1]]++;
  const tones: number[] = whole.flatMap((n, i) => Array<number>(n).fill(i));
  const cols = 20;
  return (
    <Frame title={title} desc={desc} height={(w) => (Math.min(w, 460) / cols) * 5 + parts.length * 24 + 14}>
      {(w) => {
        const step = Math.min(w, 460) / cols;
        const gridH = step * 5;
        return (
          <>
            {tones.map((t, i) => {
              const p = PAINT[parts[t].tone];
              return (
                <rect key={i} x={(i % cols) * step + 1} y={Math.floor(i / cols) * step + 1} width={step - 4} height={step - 4} fill={p.fill} stroke={p.stroke} strokeWidth="1.25" data-tip={`${parts[t].label}: ${raw[t].toFixed(1)}%`} />
              );
            })}
            {parts.map((part, i) => {
              const p = PAINT[part.tone];
              const y = gridH + 24 + i * 24;
              return (
                <g key={part.label}>
                  <rect x={1} y={y - 11} width={12} height={12} fill={p.fill} stroke={p.stroke} strokeWidth="1.25" />
                  <text x={22} y={y} className="row-label">
                    {part.label}
                    <tspan dx="8" className="val strong">
                      {part.share === null ? NA : `${raw[i].toFixed(0)}%`}
                    </tspan>
                  </text>
                </g>
              );
            })}
          </>
        );
      }}
    </Frame>
  );
}

// ---------------------------------------------------------------------------------------------
// Reliability plot: predicted vs observed rate per bin with the diagonal. Log axes for rare events,
// plain ones (`linear`) where the whole range matters.

export interface RelBin {
  pred: number;
  obs: number;
  n: number;
}

export function ReliabilityChart({ title, desc, bins, linear = false, unit = "orders" }: { title: string; desc: string; bins: RelBin[]; linear?: boolean; unit?: string }) {
  const lo = Math.log10(1e-4);
  const most = linear || bins.some((b) => Math.max(b.pred, b.obs) > 0.5) ? 1 : 0.5;
  const hi = Math.log10(most);
  const ticks = linear ? [0, 0.2, 0.4, 0.6, 0.8, 1] : [0.0001, 0.001, 0.01, 0.1, ...(most === 1 ? [1] : [])];
  const place = (v: number) => (linear ? v : (Math.log10(Math.max(v, 1e-4)) - lo) / (hi - lo));
  const lab = (v: number) => `${(v * 100).toFixed(linear ? 0 : v < 0.001 ? 2 : v < 0.01 ? 1 : 0)}%`;
  const maxN = bins.length ? Math.max(...bins.map((b) => b.n)) : 1;
  const left = 52;
  const top = 28;
  const bottom = 46;
  const plot = (w: number) => Math.min(w - left - 12, 340);
  return (
    <Frame title={title} desc={desc} height={(w) => top + plot(w) + bottom}>
      {(w) => {
        // Both axes use the same scale, so perfect calibration is a 45-degree line.
        const s = plot(w);
        const px = (v: number) => left + place(v) * s;
        const py = (v: number) => top + (1 - place(v)) * s;
        return (
          <>
            <text x={0} y={12} className="axis-label">
              What happened{linear ? "" : " (log scale)"}
            </text>
            {ticks.map((t) => (
              <g key={t}>
                <line x1={left} x2={left + s} y1={py(t)} y2={py(t)} className="grid" />
                <line x1={px(t)} x2={px(t)} y1={top} y2={top + s} className="grid" />
                <text x={left - 8} y={py(t) + 4} className="tick" textAnchor="end">
                  {lab(t)}
                </text>
                <text x={px(t)} y={top + s + 16} className="tick" textAnchor={t === ticks[0] ? "start" : "middle"}>
                  {lab(t)}
                </text>
              </g>
            ))}
            <line x1={px(linear ? 0 : 1e-4)} y1={py(linear ? 0 : 1e-4)} x2={px(most)} y2={py(most)} className="refline" />
            <text x={px(linear ? 0.03 : 0.0009)} y={py(linear ? 0.72 : 0.12)} className="note">
              dashed: prediction = outcome
            </text>
            {bins.map((b, i) => (
              <circle
                key={i}
                cx={px(b.pred)}
                cy={py(b.obs)}
                r={3.5 + 5 * Math.sqrt(b.n / maxN)}
                fill="var(--blue)"
                stroke="var(--card)"
                strokeWidth="2"
                data-tip={`predicted ${(b.pred * 100).toFixed(2)}%, happened ${(b.obs * 100).toFixed(2)}%, ${b.n.toLocaleString("en-US")} ${unit}`}
              />
            ))}
            <text x={left + s / 2} y={top + s + 38} className="axis-label" textAnchor="middle">
              What the model predicted{linear ? "" : " (log scale)"}
            </text>
          </>
        );
      }}
    </Frame>
  );
}

// ---------------------------------------------------------------------------------------------

/** How many hours a clock ran behind the real time: one line, zero at the bottom. */
export function ClockChart({ title, desc, points }: { title: string; desc: string; points: [number, number][] }) {
  const left = 40;
  const top = 28;
  const bottom = 30;
  const most = Math.max(1, ...points.map((p) => p[1] / 3600));
  const { ticks, hi } = niceAxis(0, most, 0);
  const t0 = points[0]?.[0] ?? 0;
  const t1 = points[points.length - 1]?.[0] ?? 1;
  const day = (t: number) => new Date(t * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
  // Mondays, or every second one when there is little room.
  const mondays: number[] = [];
  for (let t = Math.ceil((t0 - 4 * 86400) / 604800) * 604800 + 4 * 86400; t < t1; t += 604800) mondays.push(t);
  return (
    <Frame title={title} desc={desc} height={(w) => top + Math.min(240, Math.max(150, w * 0.32)) + bottom}>
      {(w) => {
        const h = Math.min(240, Math.max(150, w * 0.32));
        const px = (t: number) => left + ((t - t0) / (t1 - t0)) * (w - left - 8);
        const py = (hours: number) => top + (1 - hours / hi) * h;
        const line = points.map((p, i) => `${i ? "L" : "M"}${px(p[0]).toFixed(1)} ${py(Math.max(0, p[1] / 3600)).toFixed(1)}`).join("");
        const step = w < 520 ? 2 : 1;
        return (
          <>
            <text x={0} y={12} className="axis-label">
              Hours behind the real time
            </text>
            {ticks.map((t) => (
              <g key={t}>
                <line x1={left} x2={w - 8} y1={py(t)} y2={py(t)} className="grid" />
                <text x={left - 8} y={py(t) + 4} className="tick" textAnchor="end">
                  {t}
                </text>
              </g>
            ))}
            {mondays.filter((_, i) => i % step === 0).map((t) => (
              <text key={t} x={px(t)} y={top + h + 18} className="tick" textAnchor="middle">
                {day(t)}
              </text>
            ))}
            <path d={`${line}L${px(t1).toFixed(1)} ${py(0)}L${px(t0).toFixed(1)} ${py(0)}Z`} fill="var(--a3)" opacity="0.18" />
            <path d={line} fill="none" stroke="var(--a3)" strokeWidth="2" strokeLinejoin="round" />
            {points.filter((p, i) => p[1] > 3600 && points[i + 1] && points[i + 1][1] < p[1] - 3600).map((p) => (
              <circle key={p[0]} cx={px(p[0])} cy={py(p[1] / 3600)} r="4.5" fill="var(--a3)" stroke="var(--card)" strokeWidth="2" data-tip={`${day(p[0])}: ${(p[1] / 3600).toFixed(1)} hours behind, then set right`} />
            ))}
          </>
        );
      }}
    </Frame>
  );
}

// ---------------------------------------------------------------------------------------------

/** A figure: the title states the result, `sub` says what is drawn, `note` the catch. */
export function Figure({ caption, sub, note, children }: { caption: ReactNode; sub?: ReactNode; note?: ReactNode; children: ReactNode }) {
  return (
    <figure className="fig">
      <figcaption>
        <span className="fig-title">{caption}</span>
        {sub && <span className="fig-sub">{sub}</span>}
      </figcaption>
      {children}
      {note && <p className="fig-note">{note}</p>}
    </figure>
  );
}

/** The key to the visual code above. Shown once per page that has result charts. */
export function MarkKey() {
  return (
    <ul className="mark-key" aria-label="What the marks mean">
      <li>
        <i className="mk ours" /> Our method
      </li>
      <li>
        <i className="mk base" /> The simple alternative
      </li>
      <li>
        <i className="mk dim" /> A variant of ours
      </li>
      <li>
        <i className="mk wash" /> Look-alikes and wash-like volume
      </li>
    </ul>
  );
}

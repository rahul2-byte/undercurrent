// The three time charts (market, one move, one wallet), drawn with lightweight-charts.
import { AreaSeries, type AutoscaleInfo, ColorType, createChart, HistogramSeries, type IChartApi, type UTCTimestamp, createSeriesMarkers, type MouseEventParams, type SeriesMarker, LineSeries } from "lightweight-charts";
import { useEffect, useRef } from "react";
import type { Bar, Move, UnusualOrder, MinutePoint } from "../api";
import { BoatShape } from "./Boat";
import { fmtUtc, fmtDayMonth } from "../format";
import { chartColors, useTheme } from "../theme";

// What the three time charts share: colours from the current theme, UTC labels, a YES price drawn
// as water and clamped to 0-100 cents, and the traded volume as the ground under it, with no rule
// between the two so they read as one scene. It is the same picture as on the market cards, with
// axes and exact values.

type Colors = ReturnType<typeof chartColors>;

function baseChart(host: HTMLElement, c: Colors): IChartApi {
  return createChart(host, {
    autoSize: true,
    layout: {
      background: { type: ColorType.Solid, color: "transparent" },
      textColor: c.muted,
      fontFamily: "'Geist Variable', sans-serif",
      fontSize: 12,
      panes: { separatorColor: "transparent", separatorHoverColor: "transparent", enableResize: false },
    },
    grid: { vertLines: { visible: false }, horzLines: { color: c.grid } },
    crosshair: { vertLine: { color: c.muted, labelBackgroundColor: c.ink }, horzLine: { color: c.muted, labelBackgroundColor: c.ink } },
    rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.06, bottom: 0.06 } },
    timeScale: { borderColor: c.axis, timeVisible: true, secondsVisible: false, fixLeftEdge: true, fixRightEdge: true },
    // Let the page scroll when the pointer passes over a chart; pinch and drag still zoom and pan.
    handleScale: { mouseWheel: false },
    handleScroll: { mouseWheel: false, vertTouchDrag: false },
    localization: { timeFormatter: (t: number) => `${fmtUtc(t)} UTC` },
  });
}

function addPrice(chart: IChartApi, c: Colors) {
  const price = chart.addSeries(AreaSeries, {
    lineColor: c.blue,
    topColor: c.w1,
    bottomColor: c.w1,
    lineWidth: 2,
    priceLineVisible: false,
    priceFormat: { type: "custom", formatter: (p: number) => (p < -0.05 || p > 100.05 ? "" : `${p.toFixed(1)}¢`), minMove: 0.1 },
    // A YES price lives between 0 and 100 cents: pad the data range by 2 points, clamp it to
    // 0-100 and drop the default pixel margins (which would push the axis past 100).
    autoscaleInfoProvider: (original: () => AutoscaleInfo | null) => {
      const r = original();
      if (!r || !r.priceRange) return r;
      return {
        priceRange: { minValue: Math.max(0, r.priceRange.minValue - 2), maxValue: Math.min(100, r.priceRange.maxValue + 2) },
        margins: { above: 0, below: 0 },
      };
    },
  });
  // The water goes right down to the ground, so no gap is left under it.
  price.priceScale().applyOptions({ scaleMargins: { top: 0.06, bottom: 0 } });
  return price;
}

function addVolume(chart: IChartApi, c: Colors, points: { time: UTCTimestamp; value: number }[]) {
  const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });
  const volume = chart.addSeries(
    HistogramSeries,
    { color: c.w2, priceLineVisible: false, lastValueVisible: false, priceFormat: { type: "custom", formatter: (v: number) => `$${compact.format(v)}` } },
    1,
  );
  volume.setData(points);
  volume.priceScale().applyOptions({ scaleMargins: { top: 0.12, bottom: 0 }, entireTextOnly: true });
  const panes = chart.panes();
  if (panes.length > 1) panes[0].setStretchFactor(3.5);
}

// YES-price line (in cents) on top, USD volume in a second pane underneath. Bar times are unix
// seconds and lightweight-charts treats them as UTC, so the axis is UTC.
// `moves` adds one arrow per detected move at its start (snapped to the bar it falls in): its
// direction is the arrow, its kind the darkness (lasting = ink, the others lighter). Clicking an
// arrow calls onMoveClick. `unusual` adds one dot per bar that holds a top-scored order.
// The paper boat rides the price under the pointer. It is an SVG laid over the canvas and placed
// from the chart's own time-to-pixel and price-to-pixel conversions; it ignores the pointer, and it
// steps aside over an arrow so that the arrow stays in sight.
export function PriceChart({
  bars,
  moves = [],
  unusual = [],
  barSeconds = 3600,
  onMoveClick,
}: {
  bars: Bar[];
  moves?: Move[];
  unusual?: UnusualOrder[];
  barSeconds?: number;
  onMoveClick?: (id: string) => void;
}) {
  const host = useRef<HTMLDivElement>(null);
  const boat = useRef<SVGGElement>(null);
  const theme = useTheme();

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const c = chartColors();
    const kind = { information: c.ink, reverted: c.muted, resolution: c.muted };
    const chart = baseChart(el, c);
    const price = addPrice(chart, c);
    price.applyOptions({ crosshairMarkerVisible: false }); // the boat marks the spot instead
    price.setData(bars.map((b) => ({ time: b.t as UTCTimestamp, value: b.close * 100 })));
    const moveIds = new Set(moves.map((m) => m.move_id));
    const overMove = (p: MouseEventParams) => (p.hoveredObjectId && moveIds.has(String(p.hoveredObjectId)) ? String(p.hoveredObjectId) : null);
    if ((moves.length > 0 || unusual.length > 0) && bars.length > 0) {
      const barTimes = new Set(bars.map((b) => b.t));
      const moveMarkers: SeriesMarker<UTCTimestamp>[] = moves
        .map((m) => ({ m, t: Math.floor(m.start_ts / barSeconds) * barSeconds }))
        .filter(({ t }) => barTimes.has(t))
        .map(({ m, t }) => ({
          time: t as UTCTimestamp,
          position: m.direction === "up" ? ("belowBar" as const) : ("aboveBar" as const),
          shape: m.direction === "up" ? ("arrowUp" as const) : ("arrowDown" as const),
          color: kind[m.kind],
          id: m.move_id,
          size: 1.8,
        }));
      // One dot per bar: the order passed first (the API returns best score first) wins.
      const seen = new Set<number>();
      const unusualMarkers: SeriesMarker<UTCTimestamp>[] = [];
      for (const o of unusual) {
        const t = Math.floor(o.ts / barSeconds) * barSeconds;
        if (!barTimes.has(t) || seen.has(t)) continue;
        seen.add(t);
        unusualMarkers.push({ time: t as UTCTimestamp, position: "inBar" as const, shape: "circle" as const, color: c.ink, id: `u-${o.block_number}-${o.log_index}`, size: 1.1 });
      }
      createSeriesMarkers(price, [...moveMarkers, ...unusualMarkers].sort((a, b) => (a.time as number) - (b.time as number)));
      chart.subscribeClick((p) => {
        const id = overMove(p);
        if (id) onMoveClick?.(id);
      });
    }
    addVolume(chart, c, bars.map((b) => ({ time: b.t as UTCTimestamp, value: b.usd_volume })));
    chart.timeScale().fitContent();

    // The boat, at the bar under the pointer, tilted by half the local slope.
    const index = new Map(bars.map((b, i) => [b.t, i]));
    const at = (i: number) => {
      const b = bars[Math.max(0, Math.min(bars.length - 1, i))];
      const x = chart.timeScale().timeToCoordinate(b.t as UTCTimestamp);
      const y = price.priceToCoordinate(b.close * 100);
      return x === null || y === null ? null : { x, y };
    };
    const hide = () => {
      if (boat.current) boat.current.style.display = "none";
    };
    const ride = (p: MouseEventParams) => {
      const move = overMove(p);
      el.style.cursor = move && onMoveClick ? "pointer" : "";
      const i = p.point && p.time !== undefined ? index.get(p.time as number) : undefined;
      const here = i === undefined || move ? null : at(i);
      if (i === undefined || !here || !boat.current) return hide();
      // Measured over about 30 px, so that a noisy line does not make the boat jerk.
      const half = Math.max(3, Math.round(15 / chart.timeScale().options().barSpacing));
      const l = at(i - half) ?? here;
      const r = at(i + half) ?? here;
      const tilt = Math.max(-20, Math.min(20, (Math.atan2(r.y - l.y, r.x - l.x) * 180) / Math.PI / 2));
      boat.current.style.display = "";
      boat.current.style.transform = `translate(${here.x}px, ${here.y}px) rotate(${tilt}deg) scale(${el.clientWidth < 520 ? 0.6 : 0.72})`;
    };
    hide();
    chart.subscribeCrosshairMove(ride);
    el.addEventListener("pointerleave", hide);
    return () => {
      el.removeEventListener("pointerleave", hide);
      chart.unsubscribeCrosshairMove(ride);
      hide();
      chart.remove();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bars, moves, unusual, barSeconds, theme]);

  return (
    <div className="chart-wrap">
      <div ref={host} className="chart" />
      <svg className="price-boat" aria-hidden="true">
        <g ref={boat} style={{ display: "none" }}>
          <BoatShape />
        </g>
      </svg>
    </div>
  );
}

// 1-minute YES price around one move, with a vertical line at the exact start trade.
// Minutes without trades are filled (price carried forward, volume 0) so the time axis is
// proportional to real time; the line is a DOM element positioned from the chart's own
// time-to-pixel conversion, and follows zooming, scrolling and resizing.
export function MoveChart({
  series,
  move,
  endTs,
  startLabel = "start",
}: {
  series: MinutePoint[];
  move: Pick<Move, "start_ts">;
  endTs?: number;
  startLabel?: string;
}) {
  const host = useRef<HTMLDivElement>(null);
  const line = useRef<HTMLDivElement>(null);
  const endLine = useRef<HTMLDivElement>(null);
  const theme = useTheme();

  useEffect(() => {
    if (!host.current || series.length === 0) return;
    const c = chartColors();
    const chart = baseChart(host.current, c);
    const price = addPrice(chart, c);

    // Fill every minute between the first and last point (up to a sane size).
    const byMinute = new Map(series.map((s) => [s.t, s]));
    const first = series[0].t;
    const last = series[series.length - 1].t;
    const dense = (last - first) / 60 <= 3000;
    const times = dense ? Array.from({ length: (last - first) / 60 + 1 }, (_, k) => first + k * 60) : series.map((s) => s.t);
    let carry = series[0].p;
    const pricePts = [];
    const volPts = [];
    for (const t of times) {
      const s = byMinute.get(t);
      if (s) carry = s.p;
      pricePts.push({ time: t as UTCTimestamp, value: carry * 100 });
      volPts.push({ time: t as UTCTimestamp, value: s ? s.usd_volume : 0 });
    }
    price.setData(pricePts);
    addVolume(chart, c, volPts);
    chart.timeScale().fitContent();

    // The start line (and end line, when given): x of the minute, plus the seconds into it.
    const place = () => {
      for (const [el, ts] of [
        [line.current, move.start_ts],
        [endLine.current, endTs],
      ] as const) {
        if (!el) continue;
        const minute = ts === undefined ? 0 : Math.floor(ts / 60) * 60;
        const x = ts === undefined ? null : chart.timeScale().timeToCoordinate(minute as UTCTimestamp);
        if (ts === undefined || x === null) {
          el.style.display = "none";
          continue;
        }
        const spacing = chart.timeScale().options().barSpacing;
        el.style.display = "block";
        el.style.left = `${x + ((ts - minute) / 60) * spacing}px`;
      }
    };
    chart.timeScale().subscribeVisibleLogicalRangeChange(place);
    const ro = new ResizeObserver(place);
    ro.observe(host.current);
    place();
    return () => {
      ro.disconnect();
      chart.remove();
    };
  }, [series, move, endTs, theme]);

  return (
    <div className="chart-wrap">
      <div ref={host} className="chart" />
      <div ref={line} className="start-line" aria-hidden>
        <span>{startLabel}</span>
      </div>
      <div ref={endLine} className="start-line end-line" aria-hidden>
        <span>end</span>
      </div>
    </div>
  );
}

// Cumulative approximate 6 h mark-to-market gain of one wallet, in USD, over time (UTC).

export function WalletChart({ series }: { series: { time: number; value: number }[] }) {
  const host = useRef<HTMLDivElement>(null);
  const theme = useTheme();
  useEffect(() => {
    if (!host.current) return;
    const c = chartColors();
    const chart = baseChart(host.current, c);
    // Orders come in bursts and the points are evenly spaced, so a bare clock time does not say
    // which day it is: every tick names both.
    chart.applyOptions({
      timeScale: { tickMarkFormatter: (t: number) => `${fmtDayMonth(t)} ${fmtUtc(t).slice(11)}`, tickMarkMaxCharacterLength: 12, rightOffsetPixels: 36 }, // room for the last date
      rightPriceScale: { scaleMargins: { top: 0.12, bottom: 0.06 } },
    });
    const line = chart.addSeries(LineSeries, {
      color: c.blue,
      lineWidth: 2,
      priceLineVisible: false,
      priceFormat: {
        type: "custom",
        formatter: (v: number) => `${v < 0 ? "\u2212" : ""}$${Math.abs(Math.round(v)).toLocaleString("en-US")}`,
        minMove: 1,
      },
    });
    line.setData(series.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [series, theme]);
  return <div ref={host} className="card chart short wallet-chart" />;
}

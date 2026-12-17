import {
  type AutoscaleInfo,
  ColorType,
  createChart,
  createSeriesMarkers,
  HistogramSeries,
  LineSeries,
  type IChartApi,
  type SeriesMarker,
  type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef } from "react";
import type { Bar, Move, UnusualOrder } from "../api";
import { fmtUtc } from "../format";

// Colours mirror the CSS variables in styles.css (the chart draws on a canvas, so it cannot
// read CSS variables directly).
const COLORS = { text: "#8e9aa5", grid: "#1d2429", accent: "#4db6ac", volume: "#3a4650" };
// Move markers: information = accent, reverted = grey, resolution = muted (dim accent).
// Direction is the arrow shape, never red/green. Keep in sync with .kind-* in styles.css.
const KIND_COLORS = { information: "#4db6ac", reverted: "#7d8791", resolution: "#2d6e68" };
// Unusual orders: amber circles (red stays reserved for errors). Keep in sync with --amber.
const AMBER = "#e0a63c";

// YES-price line (in cents) on top, USD volume histogram in a second pane underneath.
// Bar times are unix seconds and lightweight-charts treats them as UTC, so the axis is UTC.
// `moves` adds one arrow per detected move at its start (snapped to the bar it falls in);
// clicking an arrow calls onMoveClick with the move id. `unusual` adds one amber circle per
// bar that holds a top-scored order (the caller caps how many orders it passes).
export default function PriceChart({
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

  useEffect(() => {
    if (!host.current) return;
    const chart: IChartApi = createChart(host.current, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: "transparent" },
        textColor: COLORS.text,
        fontFamily: "'IBM Plex Mono', monospace",
        fontSize: 12,
        panes: { separatorColor: COLORS.grid },
      },
      grid: { vertLines: { color: COLORS.grid }, horzLines: { color: COLORS.grid } },
      rightPriceScale: { borderColor: COLORS.grid },
      timeScale: { borderColor: COLORS.grid, timeVisible: true, secondsVisible: false },
      localization: {
        timeFormatter: (t: number) => `${fmtUtc(t)} UTC`,
      },
    });
    const price = chart.addSeries(LineSeries, {
      color: COLORS.accent,
      lineWidth: 2,
      priceLineVisible: false,
      priceFormat: { type: "custom", formatter: (p: number) => `${p.toFixed(1)}¢`, minMove: 0.1 },
      // A YES price lives between 0 and 100 cents: pad the data range by 2 points, clamp it to
      // 0-100 and drop the default pixel margins (which would push the axis past 100).
      autoscaleInfoProvider: (original: () => AutoscaleInfo | null) => {
        const r = original();
        if (!r || !r.priceRange) return r;
        return {
          priceRange: {
            minValue: Math.max(0, r.priceRange.minValue - 2),
            maxValue: Math.min(100, r.priceRange.maxValue + 2),
          },
          margins: { above: 0, below: 0 },
        };
      },
    });
    price.setData(bars.map((b) => ({ time: b.t as UTCTimestamp, value: b.close * 100 })));
    if ((moves.length > 0 || unusual.length > 0) && bars.length > 0) {
      const barTimes = new Set(bars.map((b) => b.t));
      const moveMarkers: SeriesMarker<UTCTimestamp>[] = moves
        .map((m) => ({ m, t: Math.floor(m.start_ts / barSeconds) * barSeconds }))
        .filter(({ t }) => barTimes.has(t))
        .map(({ m, t }) => ({
          time: t as UTCTimestamp,
          position: m.direction === "up" ? ("belowBar" as const) : ("aboveBar" as const),
          shape: m.direction === "up" ? ("arrowUp" as const) : ("arrowDown" as const),
          color: KIND_COLORS[m.kind],
          id: m.move_id,
          size: 1.5,
        }));
      // One circle per bar: the order passed first (the API returns best score first) wins.
      const seen = new Set<number>();
      const unusualMarkers: SeriesMarker<UTCTimestamp>[] = [];
      for (const o of unusual) {
        const t = Math.floor(o.ts / barSeconds) * barSeconds;
        if (!barTimes.has(t) || seen.has(t)) continue;
        seen.add(t);
        unusualMarkers.push({
          time: t as UTCTimestamp,
          position: "inBar" as const,
          shape: "circle" as const,
          color: AMBER,
          id: `u-${o.block_number}-${o.log_index}`,
          size: 1.2,
        });
      }
      const markers = [...moveMarkers, ...unusualMarkers].sort((a, b) => (a.time as number) - (b.time as number));
      createSeriesMarkers(price, markers);
      chart.subscribeClick((p) => {
        const id = p.hoveredObjectId ? String(p.hoveredObjectId) : "";
        if (id && onMoveClick && moves.some((m) => m.move_id === id)) onMoveClick(id);
      });
    }
    const volume = chart.addSeries(
      HistogramSeries,
      {
        color: COLORS.volume,
        priceLineVisible: false,
        priceFormat: { type: "custom", formatter: (v: number) => `$${Math.round(v).toLocaleString("en-US")}` },
      },
      1,
    );
    volume.setData(bars.map((b) => ({ time: b.t as UTCTimestamp, value: b.usd_volume })));
    const panes = chart.panes();
    if (panes.length > 1) panes[0].setStretchFactor(3);
    chart.timeScale().fitContent();
    return () => chart.remove();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bars, moves, unusual, barSeconds]);

  return <div ref={host} className="chart" />;
}

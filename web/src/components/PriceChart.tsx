import {
  type AutoscaleInfo,
  ColorType,
  createChart,
  HistogramSeries,
  LineSeries,
  type IChartApi,
  type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef } from "react";
import type { Bar } from "../api";
import { fmtUtc } from "../format";

// Colours mirror the CSS variables in styles.css (the chart draws on a canvas, so it cannot
// read CSS variables directly).
const COLORS = { text: "#8e9aa5", grid: "#1d2429", accent: "#4db6ac", volume: "#3a4650" };

// YES-price line (in cents) on top, USD volume histogram in a second pane underneath.
// Bar times are unix seconds and lightweight-charts treats them as UTC, so the axis is UTC.
export default function PriceChart({ bars }: { bars: Bar[] }) {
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
  }, [bars]);

  return <div ref={host} className="chart" />;
}

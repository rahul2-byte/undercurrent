import { type AutoscaleInfo, ColorType, createChart, HistogramSeries, LineSeries, type IChartApi, type UTCTimestamp } from "lightweight-charts";
import { fmtUtc } from "../format";
import { chartColors } from "../theme";

// What the three time charts share: black-and-white styling from the current theme, UTC labels,
// a YES-price line clamped to 0-100 cents and a volume pane under it.

export type Colors = ReturnType<typeof chartColors>;

export function baseChart(host: HTMLElement, c: Colors): IChartApi {
  return createChart(host, {
    autoSize: true,
    layout: {
      background: { type: ColorType.Solid, color: "transparent" },
      textColor: c.muted,
      fontFamily: "'IBM Plex Mono', monospace",
      fontSize: 12,
      panes: { separatorColor: c.grid },
    },
    grid: { vertLines: { visible: false }, horzLines: { color: c.grid } },
    crosshair: { vertLine: { color: c.muted, labelBackgroundColor: c.ink }, horzLine: { color: c.muted, labelBackgroundColor: c.ink } },
    rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.06, bottom: 0.06 } },
    timeScale: { borderColor: c.axis, timeVisible: true, secondsVisible: false },
    // Let the page scroll when the pointer passes over a chart; pinch and drag still zoom and pan.
    handleScale: { mouseWheel: false },
    handleScroll: { mouseWheel: false, vertTouchDrag: false },
    localization: { timeFormatter: (t: number) => `${fmtUtc(t)} UTC` },
  });
}

export function addPrice(chart: IChartApi, c: Colors) {
  return chart.addSeries(LineSeries, {
    color: c.ink,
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
}

export function addVolume(chart: IChartApi, c: Colors, points: { time: UTCTimestamp; value: number }[]) {
  const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });
  const volume = chart.addSeries(
    HistogramSeries,
    { color: c.faint, priceLineVisible: false, lastValueVisible: false, priceFormat: { type: "custom", formatter: (v: number) => `$${compact.format(v)}` } },
    1,
  );
  volume.setData(points);
  const panes = chart.panes();
  if (panes.length > 1) panes[0].setStretchFactor(3.5);
}

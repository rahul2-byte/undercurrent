import { LineSeries, type UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef } from "react";
import { fmtDayMonth, fmtUtc } from "../format";
import { chartColors, useTheme } from "../theme";
import { baseChart } from "./timeChart";

// Cumulative approximate 6 h mark-to-market gain of one wallet, in USD, over time (UTC).

export default function WalletChart({ series }: { series: { time: number; value: number }[] }) {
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

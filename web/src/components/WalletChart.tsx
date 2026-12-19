import { LineSeries, type UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef } from "react";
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
    const line = chart.addSeries(LineSeries, {
      color: c.ink,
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
  return <div ref={host} className="chart short" />;
}

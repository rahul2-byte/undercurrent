import type { UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef } from "react";
import type { Move, MinutePoint } from "../api";
import { chartColors, useTheme } from "../theme";
import { addPrice, addVolume, baseChart } from "./timeChart";

// 1-minute YES price around one move, with a vertical line at the exact start trade.
// Minutes without trades are filled (price carried forward, volume 0) so the time axis is
// proportional to real time; the line is a DOM element positioned from the chart's own
// time-to-pixel conversion, and follows zooming, scrolling and resizing.
export default function MoveChart({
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

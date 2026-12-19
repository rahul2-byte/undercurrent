import { createSeriesMarkers, type SeriesMarker, type UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef } from "react";
import type { Bar, Move, UnusualOrder } from "../api";
import { chartColors, useTheme } from "../theme";
import { addPrice, addVolume, baseChart } from "./timeChart";

// YES-price line (in cents) on top, USD volume in a second pane underneath. Bar times are unix
// seconds and lightweight-charts treats them as UTC, so the axis is UTC.
// `moves` adds one arrow per detected move at its start (snapped to the bar it falls in): its
// direction is the arrow, its kind the darkness (lasting = ink, the others lighter). Clicking an
// arrow calls onMoveClick. `unusual` adds one dot per bar that holds a top-scored order.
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
  const theme = useTheme();

  useEffect(() => {
    if (!host.current) return;
    const c = chartColors();
    const kind = { information: c.ink, reverted: c.muted, resolution: c.faint };
    const chart = baseChart(host.current, c);
    const price = addPrice(chart, c);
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
        const id = p.hoveredObjectId ? String(p.hoveredObjectId) : "";
        if (id && onMoveClick && moves.some((m) => m.move_id === id)) onMoveClick(id);
      });
    }
    addVolume(chart, c, bars.map((b) => ({ time: b.t as UTCTimestamp, value: b.usd_volume })));
    chart.timeScale().fitContent();
    return () => chart.remove();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bars, moves, unusual, barSeconds, theme]);

  return <div ref={host} className="chart" />;
}

import { createSeriesMarkers, type MouseEventParams, type SeriesMarker, type UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef } from "react";
import type { Bar, Move, UnusualOrder } from "../api";
import { chartColors, useTheme } from "../theme";
import { BoatShape } from "./Boat";
import { addPrice, addVolume, baseChart } from "./timeChart";

// YES-price line (in cents) on top, USD volume in a second pane underneath. Bar times are unix
// seconds and lightweight-charts treats them as UTC, so the axis is UTC.
// `moves` adds one arrow per detected move at its start (snapped to the bar it falls in): its
// direction is the arrow, its kind the darkness (lasting = ink, the others lighter). Clicking an
// arrow calls onMoveClick. `unusual` adds one dot per bar that holds a top-scored order.
// The paper boat rides the price under the pointer. It is an SVG laid over the canvas and placed
// from the chart's own time-to-pixel and price-to-pixel conversions; it ignores the pointer, and it
// steps aside over an arrow so that the arrow stays in sight.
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

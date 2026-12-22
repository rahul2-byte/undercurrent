import { useMemo } from "react";
import type { Bar } from "../api";

// Every market gets a picture made from its own history, cut like paper: the water is the price of
// Yes and the ground is the money traded (square root, so one busy day does not flatten the rest).
// Amber instead of blue means most of the volume is wash-like. Nothing in it is decoration.

function steps(bars: Bar[], n: number, h: number) {
  const t0 = bars[0].t;
  const span = bars[bars.length - 1].t - t0 || 1;
  const usd = Array<number>(n).fill(0);
  const price = Array<number | null>(n).fill(null);
  for (const b of bars) {
    const i = Math.min(n - 1, Math.floor(((b.t - t0) / span) * n));
    usd[i] += b.usd_volume;
    price[i] = b.close;
  }
  let last = bars[0].close;
  const filled = price.map((p) => (last = p ?? last)); // no trades: the price stays where it was
  const max = Math.max(...usd, 1);
  return {
    water: filled.map((p) => h * (0.94 - p * 0.78)),
    ground: usd.map((v) => h * (0.96 - Math.sqrt(v / max) * 0.34)),
  };
}

const area = (ys: number[], w: number, h: number) => `M0 ${h}${ys.map((y, i) => `L${((i / (ys.length - 1)) * w).toFixed(1)} ${y.toFixed(1)}`).join("")}L${w} ${h}Z`;

export default function MarketPicture({ bars, wash = false, detail = 44, w = 280, h = 112 }: { bars: Bar[] | undefined; wash?: boolean; detail?: number; w?: number; h?: number }) {
  const s = useMemo(() => (bars && bars.length > 1 ? steps(bars, detail, h) : null), [bars, detail, h]);
  return (
    <svg className={`picture${wash ? " is-wash" : ""}`} viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" aria-hidden="true">
      <path className="w1" d={`M0 0h${w}v${h}H0z`} />
      {s && <path className="w2" d={area(s.water, w, h)} />}
      {s && <path className="w3" d={area(s.ground, w, h)} />}
    </svg>
  );
}

import { fmtCents, fmtPct0, fmtUsd } from "../../format";
import type { PulseMarket } from "../../threadApi";
import { BoatShape } from "../Boat";
import { Frame } from "../eval/charts";

// The site's picture of "right now": every market that traded in the last hour, as something under
// water. Height is the chance of a sudden move within 6 hours, left to right is the money of the last
// hour. The surface lies at 80%, where a prediction is published: a market with an open prediction is
// a boat, and it sinks a little when its chance falls.

const SKY = 168;
const FLOOR = 28;
const LEVELS = [0.5, 0.25, 0.1, 0.02];
const MONEY = [1, 10, 100, 1_000, 10_000, 100_000, 1_000_000];

const short = (s: string, n: number) => (s.length <= n ? s : `${s.slice(0, n - 1).trimEnd()}…`);

export default function Surface({ pulse, speakAt, selected, onPick }: { pulse: PulseMarket[]; speakAt: number; selected?: string; onPick: (market: string) => void }) {
  const boats = pulse.filter((m) => m.has_thread);
  const fish = pulse.filter((m) => !m.has_thread);
  const top = Math.max(100_000, ...pulse.map((m) => m.usd_1h));
  return (
    <Frame
      title="Every market that traded in the last hour, by its chance of a sudden move"
      desc={`${pulse.length} markets. ${boats.length} have an open prediction: ${boats.map((b) => b.question ?? "unnamed market").join("; ") || "none"}.`}
      height={(w) => (w < 640 ? 420 : 520)}
    >
      {(w) => {
        const h = w < 640 ? 420 : 520;
        const small = w < 640;
        const left = 52;
        const right = w - (small ? 16 : 28);
        // The square root spreads the many markets with a small chance over the deep water.
        const y = (p: number) =>
          p >= speakAt ? SKY - ((p - speakAt) / (1 - speakAt)) * (SKY - 36) : SKY + (1 - Math.sqrt(Math.max(p, 0) / speakAt)) * (h - FLOOR - 14 - SKY);
        const x = (usd: number) => left + 14 + (Math.log10(Math.max(usd, 1)) / Math.log10(top)) * (right - left - 28);
        // Names: for the likeliest boats, where one fits without touching a boat or another name.
        const placed = boats.map((m) => ({ x: x(m.usd_1h) - 18, y: y(m.p) - 6, w: 36 }));
        const labels = small
          ? []
          : [...boats]
              .sort((a, b) => b.p - a.p)
              .flatMap((m) => {
                const text = short(m.question ?? "Unnamed market", 38);
                const width = text.length * 6.7 + 8;
                const bx = x(m.usd_1h);
                const ly = y(m.p) - 4;
                const lx = [bx + 22, bx - 22 - width].find((v) => v > left && v + width < w && !placed.some((q) => Math.abs(q.y - ly) < 22 && v < q.x + q.w && q.x < v + width));
                if (lx === undefined || m.p < 0.5) return [];
                placed.push({ x: lx, y: ly, w: width });
                return [{ id: m.market_id, text, x: lx, y: ly }];
              });
        const tip = (m: PulseMarket) =>
          `${m.question ?? "Unnamed market"}: ${fmtPct0(m.p)} chance. Yes at ${fmtCents(m.price)}, ${fmtUsd(m.usd_1h)} in the last hour${m.moving ? ". Moving now, so no prediction" : ""}`;
        const swell = `C${w * 0.12} ${SKY - 7} ${w * 0.22} ${SKY + 6} ${w * 0.36} ${SKY + 1}S${w * 0.6} ${SKY - 6} ${w * 0.74} ${SKY}S${w * 0.92} ${SKY + 6} ${w} ${SKY - 1}`;
        return (
          <g className="surface">
            <path className="w1" d={`M0 0H${w}V${h}H0Z`} />
            <path className="w2 surface-water" d={`M0 ${SKY}${swell}V${h}H0Z`} />
            <text className="surface-level strong" x={12} y={SKY - 10}>
              {fmtPct0(speakAt)}
              {!small && ": a prediction is published"}
            </text>
            {LEVELS.map((p) => (
              <g key={p}>
                <line className="surface-line" x1={left} x2={right} y1={y(p)} y2={y(p)} />
                <text className="surface-level" x={12} y={y(p) + 4}>
                  {fmtPct0(p)}
                </text>
              </g>
            ))}
            {fish.map((m) => (
              <circle
                key={m.market_id}
                className={`fish${m.moving ? " moving" : ""}`}
                r={m.p > 0.25 ? 5 : 3.5}
                data-tip={tip(m)}
                style={{ transform: `translate(${x(m.usd_1h).toFixed(1)}px, ${y(m.p).toFixed(1)}px)` }}
              />
            ))}
            {boats.map((m) => (
              <g
                key={m.market_id}
                className={`surface-boat${m.market_id === selected ? " on" : ""}`}
                data-tip={tip(m)}
                style={{ transform: `translate(${x(m.usd_1h).toFixed(1)}px, ${y(m.p).toFixed(1)}px)` }}
                onClick={() => onPick(m.market_id)}
              >
                <circle r="26" fill="transparent" />
                <g transform="scale(0.6)">
                  <BoatShape />
                </g>
              </g>
            ))}
            {labels.map((l) => (
              <text key={l.id} className="surface-name" x={l.x} y={l.y}>
                {l.text}
              </text>
            ))}
            {MONEY.filter((v) => v <= top && (!small || ![10, 1_000, 100_000].includes(v))).map((v) => (
              <text key={v} className="surface-level" x={x(v)} y={h - 8} textAnchor="middle">
                {v === 1 ? "$1 or less" : v >= 1e6 ? "$1M" : v >= 1000 ? `$${v / 1000}K` : `$${v}`}
              </text>
            ))}
          </g>
        );
      }}
    </Frame>
  );
}

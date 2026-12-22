import { fmtCents, fmtPp } from "../format";
import { fmtCi, fmtLogit } from "../walletApi";

// Small graphics that live inside table cells, so a column can be scanned by eye instead of read
// number by number. Every one has the exact value as text beside it or in its accessible name.

/** A YES price change on a fixed 0-100¢ track: the bar is the change, the dot is where it ended. Blue rose, grey fell. */
export function PriceTrack({ from, to }: { from: number; to: number }) {
  const W = 168;
  const x = (p: number) => 7 + p * (W - 14);
  const a = x(from);
  const b = x(to);
  return (
    <svg className={`track ${to >= from ? "up" : "down"}`} width={W} height="18" viewBox={`0 0 ${W} 18`} role="img" aria-label={`YES price from ${fmtCents(from)} to ${fmtCents(to)}, ${fmtPp((to - from) * 100)}`}>
      <line x1={x(0)} x2={x(1)} y1="9" y2="9" className="track-rail" />
      <line x1={x(0.5)} x2={x(0.5)} y1="5" y2="13" className="track-rail" />
      <line x1={a} x2={b} y1="9" y2="9" className="track-span" />
      <circle cx={b} cy="9" r="5" className="track-to" />
    </svg>
  );
}

/** An estimate with its 95% range around zero. Solid when the range is clear of zero. */
export function EdgeMark({ value, lo, hi, scale }: { value: number | null; lo: number | null; hi: number | null; scale: number }) {
  const W = 120;
  if (value === null) return null;
  const clamp = (v: number) => Math.max(-scale, Math.min(scale, v));
  const x = (v: number) => W / 2 + (clamp(v) / scale) * (W / 2 - 6);
  const clear = lo !== null && hi !== null && (lo > 0 || hi < 0);
  return (
    <svg className="track" width={W} height="18" viewBox={`0 0 ${W} 18`} role="img" aria-label={`Edge ${fmtLogit(value)}, 95% range ${fmtCi(lo, hi)}`}>
      <line x1={W / 2} x2={W / 2} y1="1" y2="17" className="track-rail" />
      {lo !== null && hi !== null && <line x1={x(lo)} x2={x(hi)} y1="9" y2="9" className="track-span" />}
      <circle cx={x(value)} cy="9" r="4" className={clear ? "track-to" : "track-from"} />
    </svg>
  );
}

/** A share of a whole. `wash` paints it amber, the colour of wash-like volume everywhere on the site. */
export function Meter({ share, wash = false, width = 72 }: { share: number | null; wash?: boolean; width?: number }) {
  if (share === null) return null;
  return (
    <span className={`meter${wash ? " wash" : ""}`} style={{ width }} aria-hidden="true">
      <span style={{ width: `${Math.max(0, Math.min(1, share)) * 100}%` }} />
    </span>
  );
}

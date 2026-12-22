// Small graphics for tables and rows: move arrows and badges, price bars, edge ranges, meters.
import { type MoveKind } from "../api";
import { fmtCents, fmtPp, KIND_HELP, fmtLogit, fmtCi } from "../format";

// The small marks of a price move. The words are chosen for a first-time reader (the code calls
// the kinds information, reverted and resolution), and the price bar is plain HTML rather than a
// fixed-size drawing so that it can stretch across a phone row or a wide column.
export const KIND_WORDS: Record<MoveKind, string> = { information: "Lasting", reverted: "Fell back", resolution: "Market settling" };

// Direction is shown by arrow shape (up / down), never by red or green.
export function Arrow({ direction }: { direction: "up" | "down" }) {
  return (
    <svg className="arrow" width="12" height="12" viewBox="0 0 12 12" role="img" aria-label={direction}>
      {direction === "up" ? <path d="M6 1 L11 8 H7.5 V11 H4.5 V8 H1 Z" /> : <path d="M6 11 L11 4 H7.5 V1 H4.5 V4 H1 Z" />}
    </svg>
  );
}

export function KindBadge({ kind }: { kind: MoveKind }) {
  return (
    <span className={`kind kind-${kind}`} title={KIND_HELP[kind]}>
      {KIND_WORDS[kind]}
    </span>
  );
}

/** A YES price change on a 0-100¢ line: the bar runs from before to after, the dot is where it ended. Blue rose, grey fell. */
export function Rail({ from, to }: { from: number; to: number }) {
  return (
    <span className={`rail ${to >= from ? "up" : "down"}`} role="img" aria-label={`YES price from ${fmtCents(from)} to ${fmtCents(to)}, ${fmtPp((to - from) * 100)}`}>
      <i className="rail-mid" />
      <i className="rail-span" style={{ left: `${Math.min(from, to) * 100}%`, width: `${Math.abs(to - from) * 100}%` }} />
      <i className="rail-dot" style={{ left: `${to * 100}%` }} />
    </span>
  );
}

// Small graphics that live inside table cells, so a column can be scanned by eye instead of read
// number by number. Every one has the exact value as text beside it or in its accessible name.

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

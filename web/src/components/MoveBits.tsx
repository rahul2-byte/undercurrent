import type { MoveKind } from "../api";
import { fmtCents, fmtPp, KIND_HELP } from "../format";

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

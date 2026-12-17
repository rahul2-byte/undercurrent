import type { MoveKind } from "../api";
import { KIND_HELP, KIND_LABELS } from "../format";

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
      {KIND_LABELS[kind]}
    </span>
  );
}

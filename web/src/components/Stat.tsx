import type { ReactNode } from "react";

// A label with a number under it. Used for headline figures. `small` is for values that are
// words or dates rather than numbers.
export default function Stat({ label, value, note, small }: { label: ReactNode; value: string; note?: ReactNode; small?: boolean }) {
  return (
    <div className="stat">
      <div className="stat-label">{label}</div>
      <div className={`stat-value${small ? " small" : ""}`}>{value}</div>
      {note && <div className="stat-note">{note}</div>}
    </div>
  );
}

import { useState } from "react";

// Why an order stands out, in words. Tables show the two strongest reasons and fold the rest away,
// because a list of fifty orders with five lines each cannot be scanned.
export default function Reasons({ items, keep = 2 }: { items: string[]; keep?: number }) {
  const [open, setOpen] = useState(false);
  if (items.length === 0) return <span className="dim">no single standout</span>;
  const shown = open ? items : items.slice(0, keep);
  return (
    <ul className="reasons">
      {shown.map((r, i) => (
        <li key={r}>
          {r}
          {i === shown.length - 1 && items.length > keep && (
            <button type="button" className="fold" aria-expanded={open} onClick={() => setOpen(!open)}>
              {open ? "show fewer" : `${items.length - keep} more`}
            </button>
          )}
        </li>
      ))}
    </ul>
  );
}

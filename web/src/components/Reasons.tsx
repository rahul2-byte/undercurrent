import { useState } from "react";

// Why an order or a wallet stands out, in words. Tables show the two strongest reasons and fold the
// rest away, because a list of fifty orders with five lines each cannot be scanned. The stored
// strings are tidied for reading (capital letter, thousands separators); no fact changes.

/** The sentences the two scorers write (trades/core.py, wallets/scores.py). Anything else is shown as stored. */
const KNOWN = [
  /^larger than (every one|[\d.]+%) of this market's last \d+ orders/,
  /^\d+x the typical order size in this market$/,
  /^\d+% of the market's last 24 h of volume in one order$/,
  /^wallet's first order in our data$/,
  /^new wallet: \d+ earlier orders, first seen [\d.]+ h ago$/,
  /^\d+% of the wallet's earlier volume was in this market$/,
  /^swept \d+ price levels$/,
  /^filled \d+ points away from the last price$/,
  /^bought (YES|NO) at \d+¢ \(longshot\)$/,
  /^first trade in \d+ h in a quiet market$/,
  /^traded against the last hour's price move$/,
  /^first trade was in the top [\d.]+% for size among wallets new to the data$/,
  /^\d+% of volume in one market$/,
  /^total volume in the top [\d.]+% of wallets$/,
  /^average order size in the top [\d.]+%$/,
  /^\d+% of volume came before a same-direction price move/,
  /^6 h markout in the top [\d.]+%/,
];

export function sentence(reason: string): string {
  if (!KNOWN.some((k) => k.test(reason))) return reason;
  const text = reason
    .replace(/(\d+)x the typical/, "$1 times the typical")
    .replace(/: 1 earlier orders/, ": 1 earlier order")
    .replace(/(?<![\d.,])\d{4,}/g, (n) => Number(n).toLocaleString("en-US"));
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export const NoReason = () => <span className="dim">No single standout</span>;

export default function Reasons({ items, keep = 2 }: { items: string[]; keep?: number }) {
  const [open, setOpen] = useState(false);
  if (items.length === 0) return <NoReason />;
  const shown = open ? items : items.slice(0, keep);
  return (
    <ul className="reasons">
      {shown.map((r, i) => (
        <li key={r}>
          {sentence(r)}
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

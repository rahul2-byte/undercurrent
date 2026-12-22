// Display helpers. One convention everywhere: YES prices are shown in cents (63.4¢),
// money as compact USD ($1.2M), counts with thousands separators, times in UTC.

const count = new Intl.NumberFormat("en-US");

export const fmtCount = (n: number): string => count.format(n);

export function fmtUsd(n: number): string {
  const abs = Math.abs(n);
  if (abs >= 1e9) return `$${(n / 1e9).toFixed(2)}B`;
  if (abs >= 1e6) return `$${(n / 1e6).toFixed(1)}M`;
  if (abs >= 1e3) return `$${(n / 1e3).toFixed(1)}K`;
  return `$${n.toFixed(0)}`;
}

export function fmtUsdExact(n: number): string {
  return `$${n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export const fmtCents = (p: number | null): string => (p === null ? "n/a" : `${(p * 100).toFixed(1)}¢`);

const pad = (n: number) => String(n).padStart(2, "0");

export function fmtUtc(ts: number, seconds = false): string {
  const d = new Date(ts * 1000);
  const date = `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
  const time = `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}${seconds ? `:${pad(d.getUTCSeconds())}` : ""}`;
  return `${date} ${time}`;
}

export function fmtDay(ts: number): string {
  return fmtUtc(ts).slice(0, 10);
}

export const shorten = (hex: string): string =>
  hex.length > 14 ? `${hex.slice(0, 6)}…${hex.slice(-4)}` : hex;

export const WINDOW_LABELS: Record<string, string> = {
  election_2024: "Election 2024",
  recent_2026: "Recent 2026",
};

export function fmtStatus(m: { closed: boolean; winner: string | null }): string {
  if (!m.closed) return "Open";
  return m.winner ? `Resolved: ${m.winner}` : "Closed";
}

// Dates in sentences: "24 Oct" and "24 Oct 2024" (UTC). Tables of events add the time.
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export const fmtDayMonth = (ts: number): string => {
  const d = new Date(ts * 1000);
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
};
export const fmtDate = (ts: number): string => `${fmtDayMonth(ts)} ${new Date(ts * 1000).getUTCFullYear()}`;
/** "27 Oct 2026, 01:41:51" */
export const fmtStamp = (ts: number): string => `${fmtDate(ts)}, ${fmtUtc(ts, true).slice(11)}`;

// --- price moves ---------------------------------------------------------------------------

export const fmtPp = (pp: number): string => `${pp >= 0 ? "+" : "\u2212"}${Math.abs(pp).toFixed(1)} pp`;

// "Kept" can be wild when a move is tiny (-725%): show it clamped to -100%..200%.
export function fmtKept(x: number): string {
  if (x < -1) return "< \u2212100%";
  if (x > 2) return "> 200%";
  return fmtPct0(x);
}

export const fmtPct0 = (x: number): string => `${(x * 100).toFixed(0)}%`;


export const KIND_HELP: Record<string, string> = {
  information: "At least 30% of the move was still there 6 hours later",
  reverted: "Less than 30% of the move was left 6 hours later",
  resolution: "The market resolved: price went past 95¢/5¢ near its end and stayed",
};

export const fmtSigned = (n: number, digits = 0): string =>
  `${n >= 0 ? "+" : "\u2212"}${Math.abs(n).toLocaleString("en-US", { maximumFractionDigits: digits })}`;

// --- unusual trades ------------------------------------------------------------------------

// Model A score: percentile among training-period orders, shown as "top x%".
export function fmtTop(p: number): string {
  const share = (1 - p) * 100;
  if (share < 0.005) return "top 0.005%";
  return `top ${share < 1 ? share.toFixed(2) : share < 10 ? share.toFixed(1) : share.toFixed(0)}%`;
}

// Model B score: a probability, usually small.
export const fmtProb = (p: number): string => (p < 0.01 ? `${(p * 100).toFixed(2)}%` : `${(p * 100).toFixed(1)}%`);

export const SPLIT_LABELS: Record<string, string> = {
  train: "train",
  embargo: "gap",
  val: "validation",
  test: "test",
};

export const fmtMinutes = (m: number): string => (m < 120 ? `${m.toFixed(0)} min` : `${(m / 60).toFixed(1)} h`);

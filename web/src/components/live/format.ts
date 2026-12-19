import { fmtUtc } from "../../format";

export function fmtDelay(s: number): string {
  if (s < 90) return `${Math.round(s)} s`;
  if (s < 5400) return `${Math.round(s / 60)} min`;
  if (s < 2 * 86_400) return `${(s / 3600).toFixed(1)} h`;
  return `${Math.round(s / 86_400)} days`;
}

/** Time of day for rows close to "now" in the data, with the date otherwise. */
export function fmtWhen(ts: number, latest: number | null): string {
  const full = fmtUtc(ts, true);
  return latest !== null && fmtUtc(latest).slice(0, 10) === full.slice(0, 10) ? full.slice(11) : full.slice(5, 16);
}

// Helpers for reading the evaluation JSONs safely. Every number on the Evaluation page comes
// from the API at runtime; these helpers turn a missing endpoint, section or field into
// null (shown as "n/a") instead of an exception, so a partly built data folder never blanks the page.

export const NA = "n/a";

/** Walk a dotted path ("test.metrics.model_b.pr_auc.value") through nested objects. Keys that
 *  themselves contain dots ("0.2-0.4", "q_lt_0.1") work: the longest-matching prefix wins. */
export function at(obj: unknown, path: string): unknown {
  return walk(obj, path.split("."));
}

function walk(cur: unknown, segs: string[]): unknown {
  if (segs.length === 0) return cur;
  if (cur === null || typeof cur !== "object") return undefined;
  const rec = cur as Record<string, unknown>;
  for (let i = 1; i <= segs.length; i++) {
    const key = segs.slice(0, i).join(".");
    if (Object.prototype.hasOwnProperty.call(rec, key)) {
      const r = walk(rec[key], segs.slice(i));
      if (r !== undefined) return r;
    }
  }
  return undefined;
}

export function num(obj: unknown, path: string): number | null {
  const v = at(obj, path);
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

export function pair(obj: unknown, path: string): [number, number] | null {
  const v = at(obj, path);
  if (Array.isArray(v) && v.length === 2 && typeof v[0] === "number" && typeof v[1] === "number") {
    return [v[0], v[1]];
  }
  return null;
}

export function list(obj: unknown, path: string): unknown[] {
  const v = at(obj, path);
  return Array.isArray(v) ? v : [];
}

export function str(obj: unknown, path: string): string | null {
  const v = at(obj, path);
  return typeof v === "string" ? v : null;
}

// --- formatting (all return "n/a" for null) ------------------------------------------------

export const fx = (x: number | null, digits = 2): string => (x === null ? NA : x.toFixed(digits));

export const fpct = (x: number | null, digits = 1): string => (x === null ? NA : `${(x * 100).toFixed(digits)}%`);

export function fsigned(x: number | null, digits = 2): string {
  if (x === null) return NA;
  return `${x >= 0 ? "+" : "\u2212"}${Math.abs(x).toFixed(digits)}`;
}

export const fint = (x: number | null): string => (x === null ? NA : Math.round(x).toLocaleString("en-US"));

export const fmult = (x: number | null, digits = 1): string => (x === null ? NA : `${x.toFixed(digits)}\u00d7`);

/** "0.0387 (0.0341 to 0.0452)" style interval text. */
export function fci(ci: [number, number] | null, f: (x: number) => string): string {
  return ci === null ? "" : ` (${f(ci[0])} to ${f(ci[1])})`;
}

export const fpp = (x: number | null, digits = 1): string =>
  x === null ? NA : `${x >= 0 ? "+" : "\u2212"}${Math.abs(x * 100).toFixed(digits)} pp`;

/** A rate with a variable number of digits: 1.14, 0.29, 0.015. */
export function frate(x: number | null): string {
  if (x === null) return NA;
  if (x >= 1) return x.toFixed(2);
  if (x >= 0.1) return x.toFixed(2);
  return x.toFixed(3);
}

export function fdate(iso: string | null): string {
  return iso ? iso.slice(0, 10) : NA;
}

/** "2026-09-04" as "4 September 2026". */
export function fday(iso: string | null): string {
  return iso ? new Date(`${iso.slice(0, 10)}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }) : NA;
}

import { fmtCents, fmtCount, fmtPct0, fmtUsd, fmtUtc } from "../../format";
import type { Post, Thread } from "../../threadApi";
import { fmtDelay } from "../live/format";
import { sentence } from "../Reasons";

// What each post says, in one headline and a few plain lines. The stored post holds numbers only;
// the wording lives here so that it can be improved without touching the log.

export interface Said {
  title: string;
  lines: string[];
}

export const clock = (ts: number) => fmtUtc(ts).slice(11);
const cents = (p: number | null | undefined) => fmtCents(p ?? null);
const points = (pp: number) => `${Math.abs(pp).toFixed(0)} points`;

/** "2 h 05 min" */
export function span(s: number): string {
  if (s < 3600) return fmtDelay(Math.max(0, s));
  const m = Math.round(s / 60);
  return m % 60 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min` : `${m / 60} h`;
}

const swing = (x: number) => (x > 0.5 ? "The price has been swinging hard" : "The price has been swinging more than usual");

/** One sentence for each reason the model leaned on, with the number behind it where there is one. */
function because(why: Post["body"]["why"], f: Post["body"]["facts"]): string[] {
  if (!Array.isArray(why)) return [];
  const say: Record<string, string> = {
    pace: f
      ? f.trades_10m > f.trades_usual_10m * 1.5
        ? `Trading has picked up: ${fmtCount(f.trades_10m)} trades in 10 minutes, usually ${f.trades_usual_10m}`
        : `Trading is unusual for this market: ${fmtCount(f.trades_10m)} trades in 10 minutes, usually ${f.trades_usual_10m}`
      : "Trading has changed pace",
    swings: swing(f?.swing_1h ?? 0),
    money: f ? `${fmtUsd(f.usd_1h)} changed hands in the last hour` : "More money than usual is changing hands",
    price: "At this price level, moves are more common",
    earlier_move: "It moved suddenly not long ago",
    topic: "Markets on this topic often jump",
    hour: "Moves are more common at this hour",
  };
  const lines = why.map(([key]) => say[key]).filter(Boolean);
  const told = why.some(([key]) => key === "pace" || key === "money");
  if (f && !told) lines.push(`For scale: ${fmtCount(f.trades_10m)} trades in the last 10 minutes and ${fmtUsd(f.usd_1h)} in the last hour`);
  return lines;
}

const SETTLED = {
  information: ["The new price held", "Six hours after the move, at least 30% of it was still there."],
  reverted: ["The price came back", "Six hours after the move, less than 30% of it was left. It still counts: a sudden move was predicted, not a lasting one."],
  resolution: ["The market was ending", "The price ran to one side and stayed there, as it does when the answer becomes known."],
} as const;

export function said(post: Post, t: Thread): Said {
  const b = post.body;
  const move = `${b.direction === "up" ? "Up" : "Down"} ${points(b.delta_pp ?? 0)}, from ${cents(b.p_before)} to ${cents(b.p_end)}`;
  switch (post.kind) {
    case "opened":
      return { title: `${fmtPct0(b.p ?? 0)} sure: a sudden move within 6 hours`, lines: because(b.why, b.facts) };
    case "update": {
      const p = b.p ?? 0;
      const was = b.p_was ?? 0;
      const title = Math.abs(p - was) >= 0.005 ? `Now ${fmtPct0(p)} sure, was ${fmtPct0(was)}` : `Still ${fmtPct0(p)} sure`;
      const same = cents(b.price) === cents(b.price_was);
      return { title, lines: [same ? `Yes still trades at ${cents(b.price)}` : `Yes trades at ${cents(b.price)}, was ${cents(b.price_was)}`] };
    }
    case "hit":
      return { title: "It moved", lines: [`${move}, starting ${span(b.lead_s ?? 0)} after the prediction`] };
    case "settled":
      return b.kind && b.kind !== "pending" ? { title: SETTLED[b.kind][0], lines: [SETTLED[b.kind][1]] } : { title: "The move settled", lines: [] };
    case "miss":
      return { title: "No sudden move came", lines: ["The 6 hours are over. This prediction counts as wrong."] };
    case "void":
      return b.why === "began_before"
        ? { title: "Too late to count", lines: ["The move had already begun when the prediction was written, so it counts neither way."] }
        : { title: "Set aside", lines: ["Trading in this market stopped, so there is nothing to check against."] };
    case "taken_back":
      return { title: "The move was withdrawn", lines: ["Later trades showed it was not a sudden move after all. The result above no longer stands."] };
    case "surprise":
      return { title: "A move we did not see coming", lines: [`${move}. No prediction was open, so this counts as missed.`] };
    case "seen":
      return {
        title: `An unusual order: ${fmtUsd(b.usd ?? 0)}, pushing Yes ${b.direction === "yes_up" ? "up" : "down"}`,
        lines: [...(b.reasons ?? []).map(sentence), `Yes traded at ${cents(b.price)}. This is a sighting, not a prediction; the price is checked again after 6 hours.`],
      };
    case "checked": {
      const by = `${Math.abs(b.change_pp ?? 0).toFixed(1)} cents`;
      if (b.outcome === "flat") return { title: "6 hours later: the price is where it was", lines: [`Yes trades at ${cents(b.price)}`] };
      return b.outcome === "with"
        ? { title: `6 hours later: ${by} the order's way`, lines: [`Yes trades at ${cents(b.price)}, was ${cents(t.price)}`] }
        : { title: `6 hours later: ${by} against the order`, lines: [`Yes trades at ${cents(b.price)}, was ${cents(t.price)}`] };
    }
  }
}

export interface Mark {
  text: string;
  tone: "open" | "yes" | "no" | "plain";
}

/** The marker on a thread: what became of it. */
export function mark(t: Thread): Mark {
  switch (t.status) {
    case "open":
      return { text: t.type === "order" ? "Watching" : "Open", tone: "open" };
    case "true":
      return { text: "Came true", tone: "yes" };
    case "false":
      return { text: "Did not happen", tone: "no" };
    case "missed":
      return { text: "We missed this", tone: "no" };
    case "void":
      return { text: "Not counted", tone: "plain" };
    case "with":
      return { text: "Price followed", tone: "plain" };
    case "against":
      return { text: "Price went against", tone: "plain" };
    case "flat":
      return { text: "Price stayed", tone: "plain" };
  }
}

/** The second line of a row in the list. */
export function gist(t: Thread, now: number): string {
  if (t.type === "forecast") {
    const sure = `${fmtPct0(t.p ?? 0)} sure`;
    if (t.status === "open") return t.due_ts && t.due_ts > now ? `${sure}, ${span(t.due_ts - now)} left` : `${sure}, waiting for the last trades`;
    if (t.status === "true") return `${sure}, moved after ${span(t.result.lead_s ?? 0)}`;
    return sure;
  }
  if (t.type === "surprise") return t.result.delta_pp ? `${t.result.direction === "up" ? "Up" : "Down"} ${points(t.result.delta_pp)}, no prediction open` : "A move that was later withdrawn";
  return t.status === "open" && t.due_ts && t.due_ts > now ? `Unusual order, checked in ${span(t.due_ts - now)}` : "Unusual order";
}

import { fmtCount, fmtUtc } from "../../format";
import type { LiveStatus } from "../../liveApi";
import Stat from "../Stat";
import { fmtDelay } from "./format";

// One card that answers, once, what you are looking at (a replay of past trades or the chain), what
// the engine is doing and how far the data goes; then the counts, then anything that limits them.
// The counts sit in fixed columns, so a new poll changes numbers without moving the page.

/** What the engine is doing, in words. A replay records how it ended; an old run may not. */
function doing(s: LiveStatus): string {
  if (s.engine === "warming") return "Starting up";
  if (s.engine === "stalled") return "Stalled";
  if (s.source === "replay") {
    if (s.engine === "running") return s.speed ? `Running at ${s.speed}× real time` : "Running as fast as possible";
    if (s.phase === "finished") return "Finished";
    return s.phase === "interrupted" ? "Stopped before the end" : "Not running";
  }
  if (s.engine !== "running") return "Not running";
  if (s.phase === "live") return "Following the chain now";
  return s.phase === "catching_up" ? "Catching up on older blocks" : "Running";
}

export default function StatusStrip({ status: s }: { status: LiveStatus }) {
  const pending = s.move_kinds.pending ?? 0;
  return (
    <section className="card live-status" aria-label="Status of this run">
      <div className="live-status-head">
        <h2>
          <i className={`live-dot${s.engine === "running" ? " on" : ""}`} aria-hidden="true" />
          {s.source === "replay" ? "Replay of past trades" : "Trades from the Polygon chain"}
        </h2>
        <p className={s.engine === "stalled" ? "live-bad" : undefined}>{doing(s)}</p>
      </div>
      <p className="live-until">
        Data up to <strong>{s.last_ts ? `${fmtUtc(s.last_ts)} UTC` : "n/a"}</strong>
        {s.last_block ? `, block ${fmtCount(s.last_block)}` : ""}
        {s.source === "live" && s.progress === null && s.behind_s !== null && `. ${fmtDelay(s.behind_s)} behind the clock`}.
      </p>

      {s.progress !== null && (
        <p className="live-progress">
          <label htmlFor="catchup">
            {s.behind_s === null ? "" : `${fmtDelay(s.behind_s)} behind the clock: `}
            {Math.round(s.progress * 100)}% done
            {s.eta_s === null ? ", time left still being measured" : `, about ${fmtDelay(s.eta_s)} left at the measured pace`}
          </label>
          <progress id="catchup" value={s.progress} max={1} />
        </p>
      )}

      <div className="stats live-counts">
        <Stat label="Move alerts" value={fmtCount(s.counts.move ?? 0)} note={`${fmtCount(pending)} pending`} />
        <Stat label="Unusual orders" value={fmtCount(s.counts.order ?? 0)} />
        <Stat label="Wash-like" value={fmtCount(s.counts.wash ?? 0)} />
        <Stat label="Withdrawn" value={fmtCount(s.withdrawn)} note="alerts of any type" />
        <Stat label="Fills per minute" value={s.fills_per_minute === null ? "n/a" : fmtCount(Math.round(s.fills_per_minute))} note="last 5 minutes of data" />
      </div>

      {s.engine === "warming" && <p className="live-note">Warming up: loading market and wallet history. No new alerts until it finishes.</p>}
      {s.engine === "stalled" && <p className="state error">The engine process is alive but has read nothing for over 3 minutes.</p>}
      {s.error && <p className="state error">The last run stopped with an error: {s.error}</p>}
      {s.late_gaps > 0 && (
        <p className="live-note">
          A later audit found missing logs in {s.late_gaps} block range{s.late_gaps === 1 ? "" : "s"} already processed. Alerts there may be incomplete.
        </p>
      )}
      {s.unaudited > 0 && (
        <p className="live-note">
          {fmtCount(s.unaudited_blocks)} blocks in {fmtCount(s.unaudited)} range{s.unaudited === 1 ? " is" : "s are"} confirmed by one node only so far; a second check is still to come.
        </p>
      )}
      {s.limited_history_until !== null && s.last_ts !== null && s.data_end_ts !== null && (
        <p className="live-note">
          Quick start: the archive ends {fmtUtc(s.data_end_ts)} and the blocks between it and this run were not read.
          {s.last_ts < s.limited_history_until
            ? ` Until ${fmtUtc(s.limited_history_until)} recent-trade windows are incomplete, so alerts are marked "limited history".`
            : " Recent-trade windows have filled since; wallet history still misses those days."}
        </p>
      )}
    </section>
  );
}

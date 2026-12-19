import { fmtCount, fmtUtc } from "../../format";
import type { LiveStatus } from "../../liveApi";
import Stat from "../Stat";
import { fmtDelay } from "./format";

export function SourceBadge({ status }: { status: LiveStatus }) {
  if (status.source === "replay") {
    return (
      <span className="source-badge replay" title="Past trades from the warehouse, fed to the engine again">
        REPLAY
      </span>
    );
  }
  return (
    <span className={`source-badge ${status.engine === "running" ? "live" : "replay"}`} title="Trades read from the Polygon chain">
      {status.engine === "running" && status.phase === "live" ? "LIVE" : status.phase === "catching_up" && status.engine === "running" ? "CATCHING UP" : "LIVE DATA, NOT RUNNING"}
    </span>
  );
}

const ENGINE: Record<string, string> = {
  running: "running",
  warming: "starting up",
  stalled: "stalled",
  stopped: "stopped",
};

export default function StatusStrip({ status: s }: { status: LiveStatus }) {
  const speed = s.source === "replay" && s.engine === "running" ? (s.speed ? `${s.speed}× real time` : "as fast as possible") : undefined;
  return (
    <>
      <div className="stats live-stats">
        <div className="stat">
          <div className="stat-label">Engine</div>
          <div className={`stat-value${s.engine === "stalled" ? " live-bad" : ""}`}>{ENGINE[s.engine]}</div>
          {speed && <div className="stat-note">{speed}</div>}
        </div>
        <Stat small label="Data up to (UTC)" value={s.last_ts ? fmtUtc(s.last_ts) : "n/a"} note={s.last_block ? `block ${fmtCount(s.last_block)}` : undefined} />
        {s.source === "live" && <Stat label="Behind" value={s.behind_s === null ? "n/a" : fmtDelay(s.behind_s)} note="wall clock minus data" />}
        <Stat label="Fills per minute" value={s.fills_per_minute === null ? "n/a" : fmtCount(Math.round(s.fills_per_minute))} note="last 5 minutes of data" />
        <Stat label="Move alerts" value={fmtCount(s.counts.move ?? 0)} note={`${fmtCount(s.move_kinds.pending ?? 0)} pending`} />
        <Stat label="Unusual orders" value={fmtCount(s.counts.order ?? 0)} />
        <Stat label="Wash-like" value={fmtCount(s.counts.wash ?? 0)} note={`${fmtCount(s.withdrawn)} alerts withdrawn`} />
      </div>
      {s.progress !== null && (
        <p className="live-progress">
          <label htmlFor="catchup">
            Catching up{s.behind_s === null ? "" : `, ${fmtDelay(s.behind_s)} behind`}: {Math.round(s.progress * 100)}% done
            {s.eta_s === null ? ", time left still being measured" : `, about ${fmtDelay(s.eta_s)} left at the measured pace`}
          </label>
          <progress id="catchup" value={s.progress} max={1} />
        </p>
      )}
      {s.engine === "warming" && (
        <p className="live-banner">Warming up: loading market and wallet history. No new alerts until it finishes.</p>
      )}
      {s.engine === "stalled" && <p className="state error">The engine process is alive but has read nothing for over 3 minutes.</p>}
      {s.error && <p className="state error">The last run stopped with an error: {s.error}</p>}
      {s.late_gaps > 0 && (
        <p className="live-banner">
          A later audit found missing logs in {s.late_gaps} block range{s.late_gaps === 1 ? "" : "s"} already processed. Alerts there may be incomplete.
        </p>
      )}
      {s.unaudited > 0 && (
        <p className="muted note">
          {fmtCount(s.unaudited_blocks)} blocks in {fmtCount(s.unaudited)} range{s.unaudited === 1 ? " is" : "s are"} confirmed by one node only so far; a second check is still to come.
        </p>
      )}
      {s.limited_history_until !== null && s.last_ts !== null && s.data_end_ts !== null && (
        <p className="live-banner">
          Quick start: the archive ends {fmtUtc(s.data_end_ts)} and the blocks between it and this run were not read.
          {s.last_ts < s.limited_history_until
            ? ` Until ${fmtUtc(s.limited_history_until)} recent-trade windows are incomplete, so alerts are marked "limited history".`
            : " Recent-trade windows have filled since; wallet history still misses those days."}
        </p>
      )}
    </>
  );
}

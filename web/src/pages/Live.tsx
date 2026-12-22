import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { Calm } from "../components/Boat";
import AlertRow from "../components/live/AlertRow";
import StatusStrip from "../components/live/StatusStrip";
import { at, fpct, num, str } from "../components/eval/evalutil";
import Loading from "../components/Loading";
import { PageHead } from "../components/Page";
import { fmtCount, fmtUtc } from "../format";
import type { LiveAlertPage, LiveRun, LiveStatus, LiveType } from "../liveApi";
import { useApi } from "../useApi";
import { useLive } from "../useLive";
import "../live.css";

const STEP = 50;
const MAX = 500;
const TYPES: [LiveType | "", string][] = [
  ["", "All"],
  ["move", "Moves"],
  ["order", "Unusual orders"],
  ["wash", "Wash-like"],
];

// The live layer as a feed: what run is shown and how far it has got, then its alerts, newest first.
// It polls, so everything keeps its place when new data arrives.

// What a reader should know before trusting a feed, with the numbers from live_eval.json.
function Caveat() {
  const { data } = useApi<Record<string, unknown>>("/api/eval/live");
  const share = (k: string) => num(data, `alerts.chain.final_kind_share.${k}`);
  const info = share("information");
  const total = num(data, "alerts.chain.alerts_total.move");
  const of = (k: string) => {
    const n = num(data, `alerts.chain.${k}`);
    return n === null || !total ? null : n / total;
  };
  const period = at(data, "period");
  const [from, to] = Array.isArray(period) ? (period as string[]) : [null, null];
  const last = to ? fmtUtc(Date.parse(`${to}T00:00:00Z`) / 1000 - 86_400).slice(0, 10) : null;
  return (
    <>
      The same three detectors, running on a stream of trades. An alert is a first guess that later trades can change.
      {info !== null && info > 0 && from && (
        <>
          {" "}
          In the test replay ({from} to {last}) about 1 in {Math.round(1 / info)} move alerts ({fpct(info, 0)}) ended as a lasting
          move; {fpct(share("reverted"), 0)} reverted and {fpct(share("resolution"), 0)} were the market finishing. {fpct(of("move_alerts_joined_to_a_later_swing"), 0)} were
          restarted at a later swing and {fpct(of("move_alerts_withdrawn"), 0)} withdrawn. <Link to="/evaluation#live">Details</Link>.
        </>
      )}
    </>
  );
}

function DriftLine() {
  const { data } = useApi<Record<string, unknown>>("/api/eval/drift");
  const flagged = num(data, "verdict.flagged");
  const total = num(data, "verdict.metrics_checked");
  if (flagged === null || total === null) return null;
  const drifted = at(data, "verdict.drifted") === true;
  return (
    <p className="muted live-drift">
      Drift check of run {str(data, "run")} ({str(data, "generated_at")?.slice(0, 10)}):{" "}
      <span className={drifted ? "hot" : undefined}>
        {drifted ? "recent data differs from the training period by more than normal variation" : "within normal week-to-week variation"}
      </span>{" "}
      ({flagged} of {total} measures above their threshold). <Link to="/evaluation#drift">See the numbers</Link>.
    </p>
  );
}

export default function LivePage() {
  const [params, setParams] = useSearchParams();
  const wanted = params.get("run") ?? "";
  const type = params.get("type") ?? "";
  const severity = params.get("severity") ?? "1";
  const market = params.get("market") ?? "";
  const hideResolution = params.get("resolution") !== "show";
  const hideReverted = params.get("reverted") === "hide";
  const hideWithdrawn = params.get("withdrawn") === "hide";
  const open = params.get("alert") ?? "";
  const [limit, setLimit] = useState(STEP);
  const [paused, setPaused] = useState(false);

  function update(changes: Record<string, string>) {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    setParams(next, { replace: true });
  }

  const runs = useLive<LiveRun[]>("/api/live/runs", 15_000, paused);
  const status = useLive<LiveStatus>(`/api/live/status${wanted ? `?run=${encodeURIComponent(wanted)}` : ""}`, 5000, paused);
  const s = status.data;
  const run = s?.exists ? (s.run ?? "") : "";

  const query = new URLSearchParams({ run, limit: String(limit), min_severity: severity });
  if (type) query.set("type", type);
  if (market) query.set("market", market);
  if (hideResolution) query.set("hide_resolution", "true");
  if (hideReverted) query.set("hide_reverted", "true");
  if (hideWithdrawn) query.set("hide_withdrawn", "true");
  const feed = useLive<LiveAlertPage>(run ? `/api/live/alerts?${query}` : null, 5000, paused);
  const items = run && feed.data?.run === run ? feed.data.items : [];

  // Tell screen readers how many alerts arrived, not the whole feed.
  const [announce, setAnnounce] = useState("");
  const seen = useRef<{ key: string; ids: Set<string> } | null>(null);
  useEffect(() => {
    if (!feed.data || feed.stale) return;
    const key = query.toString();
    const ids = new Set(feed.data.items.map((a) => a.id));
    if (seen.current?.key === key) {
      const fresh = [...ids].filter((id) => !seen.current!.ids.has(id)).length;
      if (fresh) setAnnounce(`${fresh} new alert${fresh === 1 ? "" : "s"}`);
    }
    seen.current = { key, ids };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [feed.data, feed.stale]);

  const hiddenResolutions = hideResolution && (type === "" || type === "move") ? (s?.move_kinds.resolution ?? 0) : 0;
  const lost = status.error ?? feed.error;
  const answered = feed.data?.run === run && !feed.stale;
  // A tag that would sit on every row is said once above the list.
  const shared = { caughtUp: items.length > 0 && items.every((a) => a.caught_up), limited: items.length > 0 && items.every((a) => a.limited_history) };
  const total = (s?.counts.move ?? 0) + (s?.counts.order ?? 0) + (s?.counts.wash ?? 0);

  return (
    <>
      <PageHead title="All alerts">
        <Caveat />
      </PageHead>
      {lost && (
        <p className="state error" role="alert">
          {s ? `Lost contact with the API (${lost}). Showing the last data received.` : `Could not reach the API (${lost}).`}
        </p>
      )}
      {!s && !status.error && <Loading what="the live feed" />}
      {s && !s.exists && (
        <>
          <Calm title={wanted ? `There is no run called "${wanted}"` : "No run yet, so there is nothing to show"}>
            Start one in a terminal: <code>uv run undercurrent live</code> for the chain (it first reads the blocks since the archive ends, which takes hours), or{" "}
            <code>uv run undercurrent replay --from 2026-12-08 --to 2026-12-12 --speed 60</code> to replay past trades. This page updates by itself.
          </Calm>
          {wanted && (
            <p className="live-center">
              <button type="button" onClick={() => update({ run: "" })}>
                Show the latest run
              </button>
            </p>
          )}
        </>
      )}
      {s?.exists && (
        <>
          <StatusStrip status={s} />
          <DriftLine />
          <div className="controls live-controls">
            <div className="toggle" role="group" aria-label="Alert type">
              {TYPES.map(([v, label]) => (
                <button key={v} type="button" className={type === v ? "on" : ""} aria-pressed={type === v} onClick={() => update({ type: v, alert: "" })}>
                  {label}
                </button>
              ))}
            </div>
            <select value={severity} onChange={(e) => update({ severity: e.target.value === "1" ? "" : e.target.value })} aria-label="Minimum severity">
              <option value="1">All sizes</option>
              <option value="2">Medium and large</option>
              <option value="3">Large only</option>
            </select>
            {(runs.data?.length ?? 0) > 1 && (
              <select value={wanted} onChange={(e) => update({ run: e.target.value, alert: "" })} aria-label="Run">
                <option value="">Run: {wanted ? "latest" : run}</option>
                {runs.data?.map((r) => (
                  <option key={r.name} value={r.name}>
                    {r.name} ({r.source}
                    {r.engine === "stopped" ? "" : `, ${r.engine}`})
                  </option>
                ))}
              </select>
            )}
            <span className="spacer" />
            <button type="button" aria-pressed={paused} onClick={() => setPaused(!paused)}>
              {paused ? "Resume updates" : "Pause updates"}
            </button>
          </div>
          <div className="live-hide">
            <label className="check">
              <input type="checkbox" checked={hideResolution} onChange={(e) => update({ resolution: e.target.checked ? "" : "show" })} />
              Hide market resolutions
            </label>
            <label className="check">
              <input type="checkbox" checked={hideReverted} onChange={(e) => update({ reverted: e.target.checked ? "hide" : "" })} />
              Hide reversals
            </label>
            <label className="check">
              <input type="checkbox" checked={hideWithdrawn} onChange={(e) => update({ withdrawn: e.target.checked ? "hide" : "" })} />
              Hide withdrawn
            </label>
          </div>
          {market && (
            <p className="note">
              One market only. <button type="button" onClick={() => update({ market: "" })}>Show all markets</button>
            </p>
          )}
          <p className="muted live-about">
            Newest first, times in UTC data time. {paused ? "Updates are paused." : "Updates every 5 seconds while this tab is visible."}
            {hiddenResolutions > 0 && ` ${fmtCount(hiddenResolutions)} market resolutions hidden.`}
            {shared.caughtUp && " Every alert listed was found later, while reading old blocks, not as it happened."}
            {shared.limited && " Every alert listed was raised with limited history of recent trades."}
          </p>
          <p className="sr-only" aria-live="polite">
            {announce}
          </p>
          {!feed.data && !feed.error && <Loading what="alerts" />}
          {answered && items.length === 0 && (
            <Calm title={total > 0 ? "No alerts match these filters" : s.engine === "warming" ? "Starting up" : "No alerts in this run yet"}>
              {total > 0
                ? "Choose another type or size, or untick a filter."
                : s.engine === "warming"
                  ? "Loading wallet and market history. This takes about a minute."
                  : "New ones appear here by themselves."}
            </Calm>
          )}
          {items.length > 0 && (
            <ul className={`card live-feed${feed.stale ? " stale" : ""}`}>
              {items.map((a) => (
                <AlertRow
                  key={a.id}
                  a={a}
                  run={run}
                  latest={s.last_ts}
                  paused={paused}
                  shared={shared}
                  open={open === a.id}
                  onToggle={() => update({ alert: open === a.id ? "" : a.id })}
                />
              ))}
            </ul>
          )}
          {feed.data?.next_cursor && limit < MAX && (
            <p className="more">
              <button type="button" onClick={() => setLimit(limit + STEP)}>
                Show older alerts
              </button>
            </p>
          )}
          {feed.data?.next_cursor && limit >= MAX && <p className="muted note">The newest {MAX} are shown. Use the filters to narrow the list.</p>}
        </>
      )}
    </>
  );
}

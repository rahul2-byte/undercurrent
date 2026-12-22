import { sentence } from "../Reasons";
import { useMemo } from "react";
import { Link } from "react-router";
import { fmtCents, fmtPp, fmtUsd, fmtUtc, fmtPct0, fmtProb, shorten } from "../../format";
import type { LiveAlertDetail, LiveSeries, TraderScore } from "../../liveApi";
import { useApi } from "../../useApi";
import { useLive } from "../../useLive";
import MoveChart from "../MoveChart";
import { fmtDelay } from "./format";

// The full record of one alert: what was known when it was raised beside what is known now, so a
// reader can see how a first guess changed; then the wallets and the price around it.

function Facts({ rows }: { rows: [string, string | null | undefined][] }) {
  return (
    <dl className="live-facts">
      {rows
        .filter(([, v]) => v)
        .map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
    </dl>
  );
}

function scoreText(s: TraderScore): string {
  const parts = [s.edge_6h === null ? null : `6 h edge ${s.edge_6h.toFixed(2)}`, s.q_value === null ? null : `q ${s.q_value.toFixed(2)}`];
  return `${parts.filter(Boolean).join(", ") || "scored"} (data to ${fmtUtc(s.data_through).slice(0, 10)})`;
}

function Chart({ run, id, version, label }: { run: string; id: string; version: number; label: string }) {
  const path = `/api/live/alerts/${encodeURIComponent(id)}/series?run=${encodeURIComponent(run)}&v=${version}`;
  const { data, error, loading } = useApi<LiveSeries>(path, true);
  const start = data?.start_ts ?? 0;
  const end = data?.end_ts ?? 0;
  const marks = useMemo(() => ({ start_ts: start }), [start]);
  if (error) return <p className="state error">Could not load the price chart: {error}</p>;
  if (!data) return <p className="state">{loading ? "Loading prices…" : ""}</p>;
  const last = data.series.length ? data.series[data.series.length - 1].t : null;
  if (last === null || last < start - 60) {
    return <p className="state">No price chart yet: this run writes trade files once an hour and the hour of this alert is not on disk.</p>;
  }
  return (
    <>
      <div className="live-chart">
        <MoveChart series={data.series} move={marks} startLabel={label} endTs={end > start && last >= end - 60 ? end : undefined} />
      </div>
      <p className="muted note">
        1-minute YES price from this run's own trades, up to {fmtUtc(data.complete_through ?? last)} UTC. Trade files are written hourly.
      </p>
    </>
  );
}

export default function AlertDetail({ run, id, paused }: { run: string; id: string; paused: boolean }) {
  const path = `/api/live/alerts/${encodeURIComponent(id)}?run=${encodeURIComponent(run)}`;
  const { data, error } = useLive<LiveAlertDetail>(path, 5000, paused);
  if (!data || data.alert.id !== id) {
    return <p className={`state${error ? " error" : ""}`}>{error ? `Could not load this alert: ${error}` : "Loading alert…"}</p>;
  }
  const { alert: a, payload: p, wallets } = data;
  const first = p.at_creation;
  const found = p.detected_ts ?? a.created_ts;
  return (
    <div className="live-detail-body">
      {a.status === "withdrawn" && (
        <p className="live-note">Withdrawn{a.withdrawn_reason ? `: ${a.withdrawn_reason}` : ""}. Later data no longer supports this alert.</p>
      )}
      <div className="live-columns">
        <section aria-label="Known when raised">
          <h3>Known when raised</h3>
          <Facts
            rows={[
              ["Raised (data time)", `${fmtUtc(a.created_ts, true)} UTC`],
              ["Found after", fmtDelay(a.delay_s)],
              ["Held for a name", found !== a.created_ts ? `found ${fmtUtc(found, true)}` : null],
              ["Start", first ? `${fmtUtc(first.start_ts, true)} UTC` : null],
              ["Change then", first ? `${fmtCents(first.p_before)} → ${fmtCents(first.p_end)} (${fmtPp(first.delta_pp)})` : null],
              [a.type === "order" ? "Order time" : "First fill", a.type === "move" ? null : `${fmtUtc(a.event_ts, true)} UTC`],
              ["Size", a.type === "order" && a.usd !== null ? `${fmtUsd(a.usd)} in ${p.n_fills ?? "?"} fills at ${fmtCents(a.yes_price)}` : null],
              ["Unusual score", p.unusual_score !== undefined ? `${(p.unusual_score * 100).toFixed(2)} of 100 (alert from ${((p.threshold ?? 0) * 100).toFixed(2)})` : null],
              ["Pre-move model", p.pre_move_model_prob !== undefined ? `${fmtProb(p.pre_move_model_prob)} (weak signal, see Evaluation)` : null],
            ]}
          />
          {p.reasons && p.reasons.length > 0 && (
            <ul className="reasons">
              {p.reasons.map((r) => (
                <li key={r}>{sentence(r)}</li>
              ))}
            </ul>
          )}
        </section>
        <section aria-label="Now">
          <h3>Now</h3>
          <Facts
            rows={[
              ["Status", a.status === "open" ? (a.type === "move" ? "pending: may still change" : "open: may still change") : a.status],
              ["Start", a.type === "move" && p.start_ts ? `${fmtUtc(p.start_ts, true)} UTC` : null],
              ["Change", a.type === "move" && a.delta_pp !== null ? `${fmtCents(a.p_before)} → ${fmtCents(a.p_end)} (${fmtPp(a.delta_pp)})` : null],
              ["Volume in the move", a.type === "move" && a.usd !== null ? `${fmtUsd(a.usd)}, ${p.n_trades} trades, ${a.n_wallets} wallets` : null],
              ["Kept after 6 h", p.retained !== undefined ? fmtPct0(p.retained) : null],
              ["Wash-like amount", a.type === "wash" && a.usd !== null ? `${fmtUsd(a.usd)} among ${a.n_wallets} wallets` : null],
              ["Round trips", p.n_matches !== undefined ? `${p.n_matches}, median ${fmtDelay(p.median_lag_s ?? 0)} apart` : null],
              ["Market that day", p.market_usd_day !== undefined ? `${fmtUsd(p.market_wash_usd_day ?? 0)} wash-like of ${fmtUsd(p.market_usd_day)}` : null],
              ["Last change", `${fmtUtc(a.updated_ts, true)} UTC`],
            ]}
          />
          {p.history && p.history.length > 0 && (
            <ol className="live-history">
              {p.history.map(([ts, what], i) => (
                <li key={i}>
                  <span className="mono muted">{fmtUtc(ts, true)}</span> {what.replace("kind:", "judged ")}
                </li>
              ))}
            </ol>
          )}
        </section>
      </div>
      {wallets.length > 0 && (
        <>
          <h3>{wallets.length === 1 ? "Wallet" : "Wallets"}</h3>
          <ul className="live-wallets">
            {wallets.map((w) => {
              const score = a.type === "order" ? p.trader_score : p.trader_scores?.[w.address];
              return (
                <li key={w.address}>
                  {w.known ? (
                    <Link className="mono" to={`/wallets/${w.address}`}>
                      {shorten(w.address)}
                    </Link>
                  ) : (
                    <span className="mono">{shorten(w.address)}</span>
                  )}{" "}
                  <span className="muted">{score ? scoreText(score) : "no trader score from before this alert"}</span>
                </li>
              );
            })}
          </ul>
        </>
      )}
      {a.type !== "wash" && <Chart run={run} id={a.id} version={a.updated_ts} label={a.type === "order" ? "order" : "start"} />}
      {p.note && <p className="muted note">{p.note}</p>}
      <p className="note">
        {a.market_known ? (
          <Link to={`/markets/${encodeURIComponent(a.market_id)}`}>Market page (archive data)</Link>
        ) : (
          <span className="muted">No market page: this market is newer than the archive.</span>
        )}
      </p>
    </div>
  );
}

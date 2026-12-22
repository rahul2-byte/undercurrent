// The front page (/): the live predictions, their record and how they are checked.
import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import type { Board, LiveRun, LogCheck, Thread } from "../api";
import Surface from "../components/board/Surface";
import ThreadView, { Marker } from "../components/board/ThreadView";
import { span, clock, gist } from "../components/board/words";
import { Calm } from "../components/Boat";
import Loading from "../components/Loading";
import { useTitle } from "../components/Page";
import { fmtCount, fmtPct0, fmtDelay, fmtDayMonth } from "../format";
import { DEMO, request } from "../demo";
import { useApi } from "../useApi";

// The record of this run. Hits and failures are counted by the same rule, next to what the same
// number of randomly drawn markets did, so that the first number can be judged.

function Row({ label, rate, of, tone }: { label: string; rate: number | null; of: number; tone: string }) {
  return (
    <div className={`score-row ${tone}`}>
      <span className="score-label">{label}</span>
      <span className="score-bar" aria-hidden="true">
        <i style={{ transform: `scaleX(${rate ?? 0})` }} />
      </span>
      <b>{rate === null ? "n/a" : fmtPct0(rate)}</b>
      <span className="score-of">of {fmtCount(of)}</span>
    </div>
  );
}

export function Score({ board }: { board: Board }) {
  const r = board.record;
  const judged = r.due_true + r.due_false;
  const cells: [string, string][] = [
    ["Time still running", fmtCount(r.open + r.true + r.false - judged)],
    ["Moves we missed", fmtCount(r.missed)],
    ["Typical warning", r.lead_median_s === null ? "n/a" : span(r.lead_median_s)],
  ];
  return (
    <section className="card score" aria-label="Record of this run">
      <h2>{judged ? "Predictions that came true" : "No prediction has run its 6 hours yet"}</h2>
      {judged > 0 ? (
        <>
          <Row label="Our predictions" rate={r.precision} of={judged} tone="ours" />
          <Row label="Random markets" rate={r.control_rate} of={r.control_true + r.control_false} tone="base" />
          <p className="score-note">
            For each prediction, another active market is drawn at random and judged the same way. Only predictions whose 6 hours are over are scored.
          </p>
        </>
      ) : (
        <p className="score-note">
          The first score appears 6 hours and 50 minutes after the first prediction. Hits show up sooner than failures, so an earlier score would flatter the model.
        </p>
      )}
      <dl>
        {cells.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

// The front page: what the system says is about to happen, and what became of everything it said.
// Top to bottom: the score, the picture of this minute, the threads, how it works.

type Tab = "all" | "open" | "true" | "false" | "missed" | "orders";
const TABS: [Tab, string, string][] = [
  ["all", "Predictions", "type=forecast"],
  ["open", "Open", "type=forecast&status=open"],
  ["true", "Came true", "type=forecast&status=true"],
  ["false", "Did not happen", "type=forecast&status=false"],
  ["missed", "Missed", "type=surprise&status=missed"],
  ["orders", "Unusual orders", "type=order"],
];
const EMPTY: Record<Tab, string> = {
  all: "No predictions yet",
  open: "No prediction is open right now",
  true: "None has come true yet",
  false: "None has failed yet",
  missed: "No move has been missed yet",
  orders: "No unusual orders yet",
};

/** What is on screen: the chain as it happens, or past trades played again. */
function Source({ b }: { b: Board }) {
  if (b.last_ts === null) return null;
  const on = b.engine === "running";
  const at = `${fmtDayMonth(b.last_ts)}, ${clock(b.last_ts)} UTC`;
  let text: string;
  if (b.source === "replay") text = on ? `Replaying past trades, now at ${at}` : `Replay of past trades up to ${at}`;
  else if (!on) text = `Stopped at ${at}`;
  else if (b.phase === "live") text = `Live from the blockchain, ${fmtDelay(b.behind_s ?? 0)} behind the clock`;
  else text = `Catching up on older blocks, now at ${at}`;
  return (
    <p className="board-source">
      <i className={`live-dot${on ? " on" : ""}`} aria-hidden="true" />
      {text}
    </p>
  );
}

function Seal({ run }: { run: string }) {
  const { data } = useApi<LogCheck>(`/api/live/verify?run=${encodeURIComponent(run)}`, { every: 60_000 });
  if (!data?.posts) return null;
  return data.broken_at === null ? (
    <p className="seal">
      <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M8 1.5l5 2v4c0 3.4-2 5.8-5 7-3-1.2-5-3.6-5-7v-4z" />
        <path d="M5.8 8l1.6 1.6L10.4 6.5" />
      </svg>
      All {fmtCount(data.posts)} posts checked{DEMO ? "" : " just now"}: none was changed after it was written
    </p>
  ) : (
    <p className="seal broken">Post {data.broken_at} does not match its fingerprint: the log was changed after it was written</p>
  );
}

const STEPS: [string, string][] = [
  ["Read", "Every trade on Polymarket is settled on the Polygon blockchain. The engine reads new blocks from it, usually less than half a minute after they are made."],
  ["Judge", "A model trained on 21 facts about a market's last day, such as pace, swings and money, gives the chance of a sudden move within 6 hours."],
  ["Say it", "At 80% it publishes a prediction with the time, the price and the reasons. It does not say which way the price will go."],
  ["Check it", "The move detector decides what happened. Each post carries a fingerprint of all posts before it, so changing an old one would show."],
];

export default function BoardPage() {
  useTitle(null);
  const [params, setParams] = useSearchParams();
  const wanted = params.get("run");
  const tab = (TABS.find(([k]) => k === params.get("show"))?.[0] ?? "all") as Tab;
  const picked = params.get("thread");
  const mail = useRef<HTMLDivElement>(null);
  const [all, setAll] = useState(false); // a phone shows ten threads until asked for more
  const q = wanted ? `?run=${encodeURIComponent(wanted)}` : "";
  const board = useApi<Board>(`/api/live/board${q}`, { every: 5000 });
  const runs = useApi<LiveRun[]>("/api/live/runs", { every: 30_000 });
  const b = board.data;
  const run = b?.run ?? "";
  const list = useApi<Thread[]>(run ? `/api/live/threads?run=${encodeURIComponent(run)}&limit=100&${TABS.find(([k]) => k === tab)![2]}` : null, { every: 5000 });
  const threads = list.data ?? [];
  const id = picked ?? threads[0]?.id;
  const now = b?.last_ts ?? 0;

  function update(changes: Record<string, string | null>) {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    setParams(next, { replace: true, preventScrollReset: true });
  }
  const pickMarket = async (market: string) => {
    const only = DEMO ? "limit=300" : `market=${encodeURIComponent(market)}`; // the demo has one saved list
    const r = await request(`/api/live/threads?run=${encodeURIComponent(run)}&type=forecast&status=open&${only}`);
    const found = r.ok ? ((await r.json()) as Thread[]).find((t) => t.market_id === market) : undefined;
    if (found) update({ show: "open", thread: found.id });
    mail.current?.scrollIntoView({ block: "start" });
  };
  // On a phone the list and the thread take turns: opening one starts at its top.
  useEffect(() => {
    if (picked && window.matchMedia("(max-width: 900px)").matches) mail.current?.scrollIntoView({ block: "start" });
  }, [picked]);

  if (!b) return board.error ? <p className="state error">Could not reach the API ({board.error}). Is it running?</p> : <Loading what="the board" />;
  const counts: Partial<Record<Tab, number>> = {
    all: b.record.true + b.record.false + b.record.open + b.record.void + b.record.late,
    open: b.record.open,
    true: b.record.true,
    false: b.record.false,
    missed: b.record.missed,
    orders: Object.values(b.record.orders).reduce((x, y) => x + (y ?? 0), 0),
  };
  const shown = threads.find((t) => t.id === id);

  return (
    <>
      <div className="board-hero">
        <div>
          <Source b={b} />
          <h1>It says when a market is about to move, then checks itself</h1>
          <p>
            Undercurrent watches every Polymarket trade. When a sudden price move looks likely within 6 hours, it says so here and comes back with the result, right or
            wrong.
          </p>
          <div className="actions">
            <a className="button primary" href="#threads">
              Read the predictions
            </a>
            <Link className="button" to="/research">
              See the research behind it
            </Link>
          </div>
        </div>
        {b.run && <Score board={b} />}
      </div>

      {!b.run && (
        <Calm title={wanted ? `There is no run called "${wanted}"` : "Nothing is running yet"}>
          Start it in a terminal: <code>uv run undercurrent live --quick --history-hours 24</code> follows the chain, and{" "}
          <code>uv run undercurrent replay --from 2026-12-08 --to 2026-12-09 --speed 60</code> plays past trades again. This page updates by itself.
        </Calm>
      )}

      {b.run && (
        <>
          <section className="board-now" aria-labelledby="now">
            <div className="band-head">
              <div>
                <h2 id="now">
                  {fmtCount(b.pulse.length)} markets, {b.phase === "live" && b.engine === "running" ? "right now" : `at ${clock(now)} UTC`}
                </h2>
                <p>
                  Each dot traded in the last hour. The higher it sits, the likelier a sudden move; further right means more money. A market that reaches the surface
                  gets a prediction and becomes a boat.
                </p>
              </div>
            </div>
            {b.pulse.length > 0 ? <Surface pulse={b.pulse} speakAt={b.speak_at} selected={shown?.market_id} onPick={(m) => void pickMarket(m)} /> : <Calm title="No market has been judged yet" />}
          </section>

          <section id="threads" ref={mail} className={`mail${picked ? " reading" : ""}`} aria-label="Threads">
            <div className="mail-head">
              <div className="tabs-line" role="group" aria-label="Show">
                {TABS.map(([k, label]) => (
                  <button key={k} type="button" aria-pressed={k === tab} className={k === tab ? "on" : ""} onClick={() => update({ show: k === "all" ? null : k, thread: null })}>
                    {label} <span>{fmtCount(counts[k] ?? 0)}</span>
                  </button>
                ))}
              </div>
              {(runs.data?.length ?? 0) > 1 && (
                <select value={wanted ?? ""} onChange={(e) => update({ run: e.target.value || null, thread: null })} aria-label="Run">
                  <option value="">Newest run</option>
                  {runs.data?.map((r) => (
                    <option key={r.name} value={r.name}>
                      {r.name} ({r.source})
                    </option>
                  ))}
                </select>
              )}
            </div>
            <div className="mail-body card">
              <ul className={`mail-list${list.stale ? " stale" : ""}${all ? " whole" : ""}`}>
                {threads.map((t) => (
                  <li key={t.id}>
                    <button type="button" className={t.id === id ? "on" : ""} aria-current={t.id === id ? "true" : undefined} onClick={() => update({ thread: t.id })}>
                      <span className="mail-q">{t.question ?? "A market without a name yet"}</span>
                      <time>{fmtDayMonth(t.opened_ts) === fmtDayMonth(now) ? clock(t.opened_ts) : fmtDayMonth(t.opened_ts)}</time>
                      <span className="mail-gist">{gist(t, now)}</span>
                      <Marker thread={t} />
                    </button>
                  </li>
                ))}
                {threads.length > 10 && !all && (
                  <li className="mail-more">
                    <button type="button" onClick={() => setAll(true)}>
                      Show {threads.length - 10} more
                    </button>
                  </li>
                )}
                {list.data && threads.length === 0 && <li className="mail-none">{EMPTY[tab]}</li>}
              </ul>
              <div className="mail-read">{id ? <ThreadView id={id} run={run} now={now} live={b.source === "live"} onBack={() => update({ thread: null })} /> : <Calm title={EMPTY[tab]} />}</div>
            </div>
            <Seal run={run} />
          </section>
        </>
      )}

      <section className="band last how">
        <div className="band-head">
          <div>
            <h2>How it works</h2>
            <p>The same detector that the research tested also decides whether a prediction came true.</p>
          </div>
          <Link className="go" to="/evaluation#predictions">
            How well it was tested
          </Link>
        </div>
        <ol>
          {STEPS.map(([k, v]) => (
            <li key={k}>
              <h3>{k}</h3>
              <p>{v}</p>
            </li>
          ))}
        </ol>
      </section>
    </>
  );
}

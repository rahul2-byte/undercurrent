// One thread of the live board: the price chart around it and its posts.
import { Link } from "react-router";
import type { ThreadDetail, Post } from "../../api";
import { clock, mark, said } from "./words";
import { BoatShape } from "../Boat";
import { Frame, niceAxis } from "../eval/charts";
import Loading from "../Loading";
import { fmtCents, fmtUtc, fmtDate, fmtDelay } from "../../format";
import { useApi } from "../../useApi";

// The price around one thread: three hours before the first post, then the six hours in which the
// prediction had to come true. The boat stands where the first post was written, so what lies to the
// right of it is what nobody knew yet. Time that has not come yet stays empty.

const PAD = { l: 44, r: 12, t: 30, b: 26 };

function ThreadChart({ detail, now }: { detail: ThreadDetail; now: number }) {
  const { thread: t, prices, posts } = detail;
  if (prices.length < 2) return <p className="muted note">No price chart: fewer than two trades around this post.</p>;
  const opened = t.opened_ts;
  const due = t.due_ts ?? opened + 6 * 3600;
  const from = opened - 3 * 3600;
  const to = due + 1800;
  const seen = prices.filter(([ts]) => ts >= from && ts <= to);
  const first = seen.length ? seen : prices;
  const lo = Math.min(...first.map((p) => p[1]));
  const hi = Math.max(...first.map((p) => p[1]));
  const pad = Math.max(0.03, (hi - lo) * 0.12);
  const min = Math.max(0, lo - pad);
  const max = Math.min(1, hi + pad);
  // The start that was scored. `start_ts` follows the detector, which may later date the move to a
  // bigger swing.
  const start = t.result.lead_s !== undefined ? opened + t.result.lead_s : t.result.start_ts;
  const at = [...first].reverse().find(([ts]) => ts <= opened)?.[1] ?? first[0][1];
  return (
    <Frame
      title={`Price of Yes around ${fmtUtc(opened)} UTC`}
      desc={`From ${fmtCents(first[0][1])} to ${fmtCents(first[first.length - 1][1])}, between ${fmtCents(lo)} and ${fmtCents(hi)}.${start ? ` The move started at ${clock(start)}.` : ""}`}
      height={(w) => (w < 480 ? 220 : 260)}
    >
      {(w) => {
        const h = w < 480 ? 220 : 260;
        const x = (ts: number) => PAD.l + ((Math.min(Math.max(ts, from), to) - from) / (to - from)) * (w - PAD.l - PAD.r);
        const y = (p: number) => PAD.t + (1 - (p - min) / (max - min)) * (h - PAD.t - PAD.b);
        const floor = h - PAD.b;
        const end = Math.min(now, to);
        let d = `M${x(first[0][0])} ${y(first[0][1])}`;
        for (const [ts, p] of first.slice(1)) d += `H${x(ts).toFixed(1)}V${y(p).toFixed(1)}`;
        d += `H${x(Math.max(end, first[first.length - 1][0])).toFixed(1)}`;
        const last = x(Math.max(end, first[first.length - 1][0]));
        const hours = [];
        for (let ts = Math.ceil(from / 3600) * 3600; ts <= to; ts += 3600) hours.push(ts);
        const every = w < 480 ? 3 : 2;
        return (
          <>
            {t.type !== "surprise" && <rect className="chart-window" x={x(opened)} y={PAD.t - 22} width={x(due) - x(opened)} height={floor - PAD.t + 22} />}
            {niceAxis(min * 100, max * 100, undefined, undefined, 4)
              .ticks.filter((v) => v >= min * 100 && v <= max * 100)
              .map((v) => (
                <g key={v}>
                  <line className="grid" x1={PAD.l} x2={w - PAD.r} y1={y(v / 100)} y2={y(v / 100)} />
                  <text x={PAD.l - 8} y={y(v / 100) + 4} textAnchor="end">
                    {v}¢
                  </text>
                </g>
              ))}
            {hours.filter((_, i) => i % every === 0).map((ts) => (
              <text key={ts} x={x(ts)} y={h - 8} textAnchor="middle">
                {clock(ts)}
              </text>
            ))}
            <path className="chart-water" d={`${d}V${floor}H${x(first[0][0])}Z`} />
            <path className="chart-price" d={d} />
            <line className="axis" x1={PAD.l} x2={w - PAD.r} y1={floor} y2={floor} />
            <line className="chart-opened" x1={x(opened)} x2={x(opened)} y1={PAD.t - 22} y2={floor} />
            <text className="chart-word" x={x(opened) + 6} y={PAD.t - 10}>
              {t.type === "order" ? "order seen" : t.type === "surprise" ? "noticed" : "predicted"}
            </text>
            {start !== undefined && t.type !== "order" && (
              <g>
                <line className="chart-moved" x1={x(start)} x2={x(start)} y1={x(start) - x(opened) > 84 ? PAD.t - 22 : PAD.t + 2} y2={floor} />
                <text className="chart-word moved" x={x(start) + (x(start) > w - 90 ? -6 : 6)} y={x(start) - x(opened) > 84 ? PAD.t - 10 : PAD.t + 14} textAnchor={x(start) > w - 90 ? "end" : "start"}>
                  move starts
                </text>
              </g>
            )}
            {posts.slice(1).map((p) => (p.ts <= to && p.ts <= last + to ? <circle key={p.seq} className="chart-post" cx={x(p.ts)} cy={floor} r="3.5" data-tip={`Post at ${clock(p.ts)}`} /> : null))}
            <g transform={`translate(${x(opened)} ${y(at)}) scale(0.62)`}>
              <BoatShape />
            </g>
          </>
        );
      }}
    </Frame>
  );
}

// One event, told like an e-mail conversation: the first post, what changed, and how it ended.

const TONE: Partial<Record<Post["kind"], string>> = { hit: "yes", miss: "no", surprise: "no" };

export function Marker({ thread }: { thread: ThreadDetail["thread"] }) {
  const m = mark(thread);
  return <span className={`marker ${m.tone}`}>{m.text}</span>;
}

function PostItem({ post, detail, live }: { post: Post; detail: ThreadDetail; live: boolean }) {
  const s = said(post, detail.thread);
  const day = fmtDate(post.ts) === fmtDate(detail.thread.opened_ts) ? "" : `${fmtDate(post.ts).replace(/ \d{4}$/, "")}, `;
  return (
    <li className={`post ${TONE[post.kind] ?? ""}`}>
      <p className="post-meta">
        <time dateTime={new Date(post.ts * 1000).toISOString()}>
          {day}
          {clock(post.ts)}
        </time>
        <span className="post-print mono" title={`Fingerprint of this post and all before it: ${post.hash}`}>
          {post.hash.slice(0, 8)}
        </span>
      </p>
      <h3>{s.title}</h3>
      {s.lines.length > 0 && (post.kind === "opened" || post.kind === "seen" ? (
        <ul>
          {s.lines.map((l) => (
            <li key={l}>{l}</li>
          ))}
        </ul>
      ) : (
        <p>{s.lines.join(". ")}</p>
      ))}
      {live && post.kind !== "settled" && <p className="post-late">Written {fmtDelay(Math.max(0, post.wall - post.ts))} after the trades</p>}
    </li>
  );
}

export default function ThreadView({ id, run, now, live, onBack }: { id: string; run: string; now: number; live: boolean; onBack: () => void }) {
  const { data, error } = useApi<ThreadDetail>(`/api/live/threads/${encodeURIComponent(id)}?run=${encodeURIComponent(run)}`, { every: 5000 });
  if (!data || data.thread.id !== id) return error ? <p className="state error">Could not load this thread: {error}</p> : <Loading what="the thread" />;
  const t = data.thread;
  return (
    <article className="thread">
      <button type="button" className="thread-back" onClick={onBack}>
        All threads
      </button>
      <header className="thread-head">
        <h2>{t.question ?? "A market without a name yet"}</h2>
        <Marker thread={t} />
      </header>
      <p className="thread-sub">
        {fmtDate(t.opened_ts)}, {fmtUtc(t.opened_ts).slice(11)} UTC
        {t.due_ts && t.type === "forecast" && `. Answer due by ${clock(t.due_ts)}`}
        {t.market_known && (
          <>
            {" "}
            <Link className="go" to={`/markets/${encodeURIComponent(t.market_id)}`}>
              Market history
            </Link>
          </>
        )}
      </p>
      {!t.in_time && <p className="callout">Written while reading older blocks, so nobody could have used it in time. It is not in the score.</p>}
      <ThreadChart detail={data} now={now} />
      <ol className="posts">
        {data.posts.map((p) => (
          <PostItem key={p.seq} post={p} detail={data} live={live} />
        ))}
        {t.status === "open" && t.due_ts && (
          <li className="post waiting">
            <p>{t.due_ts > now ? `Waiting. The result will be posted here by ${clock(t.due_ts)} UTC` : "Time is up. The result follows once the last trades are in"}</p>
          </li>
        )}
      </ol>
    </article>
  );
}

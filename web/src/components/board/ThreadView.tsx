import { Link } from "react-router";
import { fmtDate, fmtUtc } from "../../format";
import type { Post, ThreadDetail } from "../../threadApi";
import { useLive } from "../../useLive";
import { fmtDelay } from "../live/format";
import Loading from "../Loading";
import ThreadChart from "./ThreadChart";
import { clock, mark, said } from "./words";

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
  const { data, error } = useLive<ThreadDetail>(`/api/live/threads/${encodeURIComponent(id)}?run=${encodeURIComponent(run)}`, 5000);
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

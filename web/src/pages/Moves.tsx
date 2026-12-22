import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import type { MoveKind, MovePage } from "../api";
import { Calm } from "../components/Boat";
import Loading from "../components/Loading";
import { KindBadge, KIND_WORDS, Rail } from "../components/MoveBits";
import MoveTable from "../components/MoveTable";
import { HowTo, PageHead, Pager } from "../components/Page";
import { fmtCount, KIND_HELP } from "../format";
import "../market.css";
import { useApi } from "../useApi";

const PAGE = 50;
const KINDS = ["information", "reverted", "resolution", "all"] as const;

// The heading says which list this is, so that a filtered view is never mistaken for every move.
const HEADS: Record<string, { title: string; which: string }> = {
  information: { title: "Price moves that lasted", which: "Listed here: the ones where at least 30% of the change was still there six hours later." },
  reverted: { title: "Price moves that fell back", which: "Listed here: the ones where less than 30% of the change was left six hours later." },
  resolution: { title: "Price moves as markets settled", which: "Listed here: the ones where the question got its answer and the price ran past 95¢ or 5¢ and stayed." },
  all: { title: "Price moves", which: "Listed here: all three kinds." },
};

// The feed of the biggest price moves across markets. Filters live in the URL, like on the
// Markets page. The default view shows `information` moves only: resolution and reverted moves
// would otherwise fill the top of a list sorted by size.
export default function MovesPage() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const window = params.get("window") ?? "";
  const kind = params.get("kind") ?? "information";
  const direction = params.get("direction") ?? "";
  const minPp = params.get("min_pp") ?? "";
  const sort = params.get("sort") ?? "size";
  const page = Math.max(0, Number(params.get("page") ?? 0) || 0);

  const [draft, setDraft] = useState(q);
  useEffect(() => {
    if (draft === q) return;
    const id = setTimeout(() => update({ q: draft, page: "" }), 300);
    return () => clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draft]);
  // Back, forward or a link can change the URL from outside; the box then follows it.
  useEffect(() => setDraft(q), [q]);

  function update(changes: Record<string, string>) {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    setParams(next, { replace: true });
  }

  const query = new URLSearchParams({ sort, limit: String(PAGE), offset: String(page * PAGE) });
  if (q) query.set("q", q);
  if (window) query.set("window", window);
  if (kind !== "all") query.set("kind", kind);
  if (direction) query.set("direction", direction);
  if (minPp) query.set("min_pp", minPp);
  const { data, error, loading } = useApi<MovePage>(`/api/moves?${query}`, true);
  const pager = data && { page, total: data.total, offset: data.offset, count: data.items.length, onPage: (p: number) => update({ page: String(p) }) };
  const head = HEADS[kind] ?? HEADS.all;
  const none = data?.total === 0 && !q && !window && !direction && !minPp && kind === "all";

  return (
    <>
      <PageHead title={head.title} tab="Price moves">
        Moments when a market's price changed far more than is normal for that market, each dated to the exact trade that started it. {head.which} Open a move to see
        who traded and what was in the news.
      </PageHead>
      <div className="controls kind-bar">
        <div className="toggle" role="group" aria-label="Kind">
          {KINDS.map((k) => (
            <button key={k} type="button" className={k === kind ? "on" : ""} aria-pressed={k === kind} onClick={() => update({ kind: k === "information" ? "" : k, page: "" })}>
              {k === "all" ? "All" : KIND_WORDS[k as MoveKind]}
            </button>
          ))}
        </div>
        {pager && <Pager {...pager} />}
      </div>
      <div className="controls list-bar">
        <input type="search" placeholder="Search question or event" value={draft} onChange={(e) => setDraft(e.target.value)} aria-label="Search moves" />
        <select value={direction} onChange={(e) => update({ direction: e.target.value, page: "" })} aria-label="Direction">
          <option value="">Up and down</option>
          <option value="up">Up</option>
          <option value="down">Down</option>
        </select>
        <select value={minPp} onChange={(e) => update({ min_pp: e.target.value, page: "" })} aria-label="Minimum size">
          <option value="">Any size</option>
          <option value="10">At least 10 pp</option>
          <option value="20">At least 20 pp</option>
          <option value="40">At least 40 pp</option>
        </select>
        <select value={window} onChange={(e) => update({ window: e.target.value, page: "" })} aria-label="Window">
          <option value="">All windows</option>
          <option value="election_2024">Election 2024</option>
          <option value="recent_2026">Recent 2026</option>
        </select>
        <select value={sort} onChange={(e) => update({ sort: e.target.value, page: "" })} aria-label="Sort">
          <option value="size">Sort: size</option>
          <option value="recent">Sort: most recent</option>
          <option value="z">Sort: z-score</option>
        </select>
      </div>
      <div className="list-key">
        <HowTo label="How to read the list">
          <dl>
            <dt>
              <Rail from={0.3} to={0.75} />
            </dt>
            <dd>
              The YES price before and after the move: the bar runs between the two and the dot is where it ended. Blue rose, grey fell. The line runs from 0¢ to 100¢, with a
              tick at 50¢.
            </dd>
            <dt>
              <KindBadge kind="information" />
            </dt>
            <dd>{KIND_HELP.information}. It does not mean anyone knew anything.</dd>
            <dt>
              <KindBadge kind="reverted" />
            </dt>
            <dd>{KIND_HELP.reverted} (a reverted move).</dd>
            <dt>
              <KindBadge kind="resolution" />
            </dt>
            <dd>{KIND_HELP.resolution} (a resolution move).</dd>
          </dl>
        </HowTo>
      </div>
      {error && <p className="state error">Could not load moves: {error}</p>}
      {!error && !data && loading && <Loading what="moves" />}
      {data && data.items.length === 0 && (
        <Calm title={none ? "No moves yet" : "No moves match these filters"}>
          {none ? (
            <>
              Run <code>uv run undercurrent detect-moves</code> to create them.
            </>
          ) : (
            "Try another kind of move, a smaller minimum size or a shorter search."
          )}
        </Calm>
      )}
      {data && data.items.length > 0 && (
        <div className={loading ? "stale" : undefined}>
          <MoveTable items={data.items} showMarket showKind={kind === "all"} />
          <p className="muted note">{fmtCount(data.total)} moves match. * means the data ends less than 6 hours after the move.</p>
          {pager && <Pager {...pager} foot />}
        </div>
      )}
    </>
  );
}

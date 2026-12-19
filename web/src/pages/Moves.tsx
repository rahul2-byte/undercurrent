import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import type { MovePage } from "../api";
import MoveTable from "../components/MoveTable";
import { HowTo, PageHead, Pager } from "../components/Page";
import { PriceTrack } from "../components/Inline";
import { KindBadge } from "../components/MoveBits";
import { fmtCount, KIND_HELP } from "../format";
import { useApi } from "../useApi";

const PAGE = 50;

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

  return (
    <>
      <PageHead title="Price moves">
        Moments when a market's price changed far more than is normal for that market. Each one is dated to the exact trade that started it. Open a move to
        see who traded and what was in the news.
      </PageHead>
      <HowTo label="Three kinds of move, and how to read the line" open>
        <dl>
          <dt>
            <PriceTrack from={0.3} to={0.75} />
          </dt>
          <dd>The YES price before (hollow) and after (solid) the move. The line runs from 0¢ to 100¢, with a tick at 50¢.</dd>
          <dt>
            <KindBadge kind="information" />
          </dt>
          <dd>{KIND_HELP.information}. It does not mean anyone knew anything.</dd>
          <dt>
            <KindBadge kind="reverted" />
          </dt>
          <dd>{KIND_HELP.reverted}.</dd>
          <dt>
            <KindBadge kind="resolution" />
          </dt>
          <dd>{KIND_HELP.resolution}.</dd>
        </dl>
      </HowTo>
      <div className="controls">
        <input
          type="search"
          placeholder="Search question or event"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          aria-label="Search moves"
        />
        <select value={kind} onChange={(e) => update({ kind: e.target.value === "information" ? "" : e.target.value, page: "" })} aria-label="Kind">
          <option value="information">Lasting moves</option>
          <option value="reverted">Reverted moves</option>
          <option value="resolution">Resolution moves</option>
          <option value="all">All kinds</option>
        </select>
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
        {data && <Pager page={page} total={data.total} offset={data.offset} count={data.items.length} onPage={(p) => update({ page: String(p) })} />}
      </div>
      {error && <p className="state error">Could not load moves: {error}</p>}
      {!error && !data && loading && <p className="state">Loading moves…</p>}
      {data && data.items.length === 0 && (
        <p className="state">
          {data.total === 0 && !q && !window && !direction && !minPp && kind === "all"
            ? "No moves yet. Run `uv run undercurrent detect-moves` to create them."
            : "No moves match these filters."}
        </p>
      )}
      {data && data.items.length > 0 && (
        <div className={loading ? "stale" : undefined}>
          <MoveTable items={data.items} showMarket />
          <p className="muted note">{fmtCount(data.total)} moves match. * means the data ends less than 6 hours after the move.</p>
        </div>
      )}
    </>
  );
}

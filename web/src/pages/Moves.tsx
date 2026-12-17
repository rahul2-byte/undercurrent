import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import type { MovePage } from "../api";
import MoveTable from "../components/MoveTable";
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

  const from = data ? data.offset + 1 : 0;
  const to = data ? data.offset + data.items.length : 0;

  return (
    <>
      <h1>Price moves</h1>
      <p className="lede">
        Sustained price changes found in focus markets: unusually large against the market's own recent volatility, with
        the start located at the exact trade. {KIND_HELP[kind] ? `Showing: ${KIND_HELP[kind].toLowerCase()}.` : ""}
      </p>
      <div className="controls">
        <input
          type="search"
          placeholder="Search question or event"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          aria-label="Search moves"
        />
        <select value={kind} onChange={(e) => update({ kind: e.target.value === "information" ? "" : e.target.value, page: "" })} aria-label="Kind">
          <option value="information">Information</option>
          <option value="reverted">Reverted</option>
          <option value="resolution">Resolution</option>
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
        <span className="spacer" />
        <span className="muted mono">
          {data && data.total > 0 ? `${fmtCount(from)}-${fmtCount(to)} of ${fmtCount(data.total)}` : ""}
        </span>
        <button type="button" disabled={page === 0} onClick={() => update({ page: String(page - 1) })}>
          Previous
        </button>
        <button type="button" disabled={!data || to >= data.total} onClick={() => update({ page: String(page + 1) })}>
          Next
        </button>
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
          <p className="muted note">Kept = share of the move still there 6 hours after it ended; * means the data ends sooner.</p>
        </div>
      )}
    </>
  );
}

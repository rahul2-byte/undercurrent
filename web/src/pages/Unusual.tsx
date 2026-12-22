import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import type { PremoveEval, UnusualPage } from "../api";
import { Calm } from "../components/Boat";
import Loading from "../components/Loading";
import { PageHead, Pager } from "../components/Page";
import FindingNote from "../components/FindingNote";
import Term from "../components/Term";
import UnusualTable from "../components/UnusualTable";
import { fpct } from "../components/eval/evalutil";
import { fmtDate } from "../format";
import { useApi } from "../useApi";
import "../data.css";

const PAGE = 50;

// The feed of scored orders. Model toggle: "Unusual" ranks by Model A (an Isolation Forest, how
// atypical the order is for its market and wallet), "Pre-move" ranks by Model B (probability that
// an information move in the same direction followed within 6 hours). Once the rebuilt model has
// scored the orders, "Pre-move" shows only those: all of them are later than its training data, so
// each row can say what happened next. Filters live in the URL.
export default function UnusualPageView() {
  const [params, setParams] = useSearchParams();
  const model = params.get("model") === "b" ? "b" : "a";
  const q = params.get("q") ?? "";
  const window = params.get("window") ?? "";
  const minUsd = params.get("min_usd") ?? "100";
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

  const query = new URLSearchParams({ model, min_usd: minUsd, limit: String(PAGE), offset: String(page * PAGE) });
  if (q) query.set("q", q);
  if (window) query.set("window", window);
  const { data, error, loading } = useApi<UnusualPage>(`/api/unusual-trades?${query}`, true);

  const rebuilt = model === "b" && data?.premove_model === "rebuilt";
  const test = useApi<PremoveEval>(rebuilt ? "/api/eval/premove" : null).data;

  const pager = (foot: boolean) =>
    data && data.total > 0 && <Pager foot={foot} page={page} total={data.total} offset={data.offset} count={data.items.length} onPage={(p) => update({ page: String(p) })} />;

  return (
    <>
      <PageHead title="Unusual orders">
        Orders that look least like the others, with the reasons in words. This is a description, not a warning, and most have ordinary explanations.
      </PageHead>
      <FindingNote id="trade-anomaly" />
      <div className="controls filters">
        <div className="toggle" role="group" aria-label="Model">
          <button type="button" className={model === "a" ? "on" : ""} aria-pressed={model === "a"} onClick={() => update({ model: "", page: "" })}>
            Unusual
          </button>
          <button type="button" className={model === "b" ? "on" : ""} aria-pressed={model === "b"} onClick={() => update({ model: "b", page: "" })}>
            Pre-move
          </button>
        </div>
        <input
          type="search"
          placeholder="Search question or event"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          aria-label="Search trades"
        />
        <select value={minUsd} onChange={(e) => update({ min_usd: e.target.value === "100" ? "" : e.target.value, page: "" })} aria-label="Minimum size">
          <option value="0">Any size</option>
          <option value="100">At least $100</option>
          <option value="1000">At least $1,000</option>
          <option value="10000">At least $10,000</option>
        </select>
        {!rebuilt && (
          <select value={window} onChange={(e) => update({ window: e.target.value, page: "" })} aria-label="Window">
            <option value="">All windows</option>
            <option value="election_2024">Election 2024</option>
            <option value="recent_2026">Recent 2026</option>
          </select>
        )}
      </div>
      <div className="listbar">
        <p>
          {model === "a"
            ? "Most unusual first: how far the order is from typical orders."
            : "Highest estimated chance of a lasting move in the order's direction within 6 hours first. The test showed this reflects the market, not the person trading."}
        </p>
        {pager(false)}
      </div>
      <p className="key-line" hidden={data?.items.length === 0}>
        <strong>Bold</strong> marks the top 1% on the <Term k="unusual">unusual</Term> score and 5% or more on the <Term k="premove">pre-move</Term> score.
        {rebuilt && data?.from_ts ? (
          <>
            {" "}
            Every order here is from {fmtDate(data.from_ts)} or later, after everything the model was trained on.
            {test && (
              <>
                {" "}
                A lasting move followed {fpct(test.scores.v2.precision_top_1pct)} of the 1% it scored highest, against {fpct(test.base_rate)} of all orders.
              </>
            )}
          </>
        ) : (
          <>
            {" "}
            Rows marked "train" were used to build the models (<Term k="split">set</Term>), so only "test" rows are a fair result.
          </>
        )}
      </p>
      {error && <p className="state error">Could not load trades: {error}</p>}
      {!error && !data && loading && <Loading what="trades" />}
      {data &&
        data.items.length === 0 &&
        (data.total === 0 && !q && !window && minUsd === "0" ? (
          <Calm title="No scored trades yet">
            Run <code>uv run undercurrent score-trades</code> to create them.
          </Calm>
        ) : (
          <Calm title="No trades match these filters">Try a smaller minimum size, all windows or a different search.</Calm>
        ))}
      {data && data.items.length > 0 && (
        <div className={loading ? "stale" : undefined}>
          <UnusualTable items={data.items} showMarket outcome={rebuilt} />
          {pager(true)}
        </div>
      )}
    </>
  );
}

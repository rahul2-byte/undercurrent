import { NA, fdate, fpct, num, str } from "./evalutil";
import type { Json } from "./useEvalData";
import type { ApiState } from "../../useApi";

// The move explainer's evaluation (/api/eval/explainer): what was searched, what the rules
// concluded, and how often the same news rule fires when nothing happened. Missing fields show
// as n/a, so an older or partly built evaluation file still renders.

const count = (x: number | null) => (x === null ? NA : x.toLocaleString("en-US"));
const mins = (x: number | null) => (x === null ? NA : `${x.toLocaleString("en-US")} min`);

function Table({ caption, head, rows }: { caption: string; head: string[]; rows: string[][] }) {
  return (
    <table className="eval-table narrow">
      <caption>{caption}</caption>
      <thead>
        <tr>
          {head.map((h, i) => (
            <th key={h} className={i ? "num" : undefined}>
              {h}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r[0]}>
            {r.map((c, i) => (
              <td key={head[i]} className={i ? "num mono" : undefined}>
                {c}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Results({ d }: { d: Json }) {
  const drivers = ["news", "flow", "unclear"].map((k) => {
    const n = num(d, `driver_distribution.all.${k}`);
    const total = num(d, "universe.n_moves");
    return [k, count(n ?? 0), total ? fpct((n ?? 0) / total) : NA];
  });
  const groups: [string, string][] = [
    ["All moves the news rule applies to", "report_split"],
    ["Markets about a match (before it starts)", "report_split_match"],
    ["Other markets", "report_split_other"],
  ];
  const placebo = groups.map(([label, k]) => {
    const week = `placebo_news_rate.${k}.same_frame_week_earlier`;
    return [
      label,
      count(num(d, `${week}.n`)),
      fpct(num(d, `${week}.real_strong`)),
      fpct(num(d, `${week}.week_earlier_strong`)),
    ];
  });
  const llm = str(d, "llm.status");
  return (
    <>
      <p className="eval-text">
        {count(num(d, "universe.n_moves"))} moves; news searched for {count(num(d, "news_coverage.n_searched"))} of them
        (headlines only, GDELT English feed). A relevant headline was found for{" "}
        {fpct(num(d, "news_coverage.share_with_relevant_news"))} of searched moves.
      </p>
      <Table caption="Driver labels of the rule-based explainer" head={["Driver", "Moves", "Share"]} rows={drivers} />
      <Table
        caption="Placebo: a matching headline from 3 h before to 30 min after the move start, against the same frame one week earlier, when nothing had happened (events not used to choose the rule)"
        head={["Moves", "Count", "Around the move", "A week earlier"]}
        rows={placebo}
      />
      <p className="eval-text">
        Where the two columns are close, a headline near a move says little about its cause. Moves that start during a
        match get no driver at all ({fpct(num(d, "driver_distribution.in_play_share"))} of moves): the price follows the
        play.
      </p>
      <p className="eval-text">
        Where a relevant headline was found, the median time from the first trade to the first headline seen was{" "}
        {mins(num(d, "lead_time.minutes_all_with_news.median"))}. Trading clearly came first in{" "}
        {fpct(num(d, "lead_time.share_trading_clearly_before_news"))} of searched moves. A headline can be published
        earlier than GDELT saw it, and the search misses articles whose headline does not name the subject.
      </p>
      <p className="eval-text muted">
        LLM explanations: {llm === "run" ? `${count(num(d, "llm.n_ok"))} moves` : (llm ?? NA)}. No accuracy number
        exists until the hand-label file is filled.
      </p>
    </>
  );
}

export default function ExplainerSection({ state }: { state: ApiState<Json> }) {
  const d = state.data;
  return (
    <section id="explainer" className="eval-section" aria-labelledby="explainer-h">
      <div className="eval-head">
        <h2 id="explainer-h">5. Move explainer</h2>
        <span className="evbadge evbadge-mixed">{d ? "Evaluation available" : "Pending"}</span>
      </div>
      {state.loading && <p className="state">Loading explainer evaluation…</p>}
      {!state.loading && !d && <p className="eval-text muted">Explainer evaluation: pending.</p>}
      {d && (
        <>
          <p className="eval-text">
            Generated {fdate(str(d, "generated_at"))}. Method and limits: <code>docs/methods/explainer.md</code>.
          </p>
          <Results d={d} />
        </>
      )}
    </section>
  );
}

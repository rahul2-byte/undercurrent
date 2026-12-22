// The Results page (/evaluation): a scoreboard, then one section for each tested question.
import { useEffect } from "react";
import { Link, useLocation } from "react-router";
import { ClockChart, Figure, MarkKey } from "../components/eval/charts";
import { fci, fdate, fx, num, pair, str, fint, fpct, list } from "../components/eval/evalutil";
import ExplainerSection from "../components/eval/ExplainerSection";
import { type Finding, Verdict, type EvalData, type Json, findings, useEvalData } from "../components/eval/findings";
import ForecastSection from "../components/eval/ForecastSection";
import JumpNav from "../components/eval/JumpNav";
import MovesSection from "../components/eval/MovesSection";
import PredictionsSection from "../components/eval/PredictionsSection";
import { Limits, ResultTable, Section } from "../components/eval/Section";
import TradersSection from "../components/eval/TradersSection";
import TradeSection from "../components/eval/TradeSection";
import WashSection from "../components/eval/WashSection";
import { PageHead } from "../components/Page";
import type { ApiState } from "../useApi";

// The five results at a glance, for a reader with one minute: each question with its answer, what
// was measured and our number beside the alternative. It reads the same Finding cards as the
// overview, so the two pages cannot disagree.
function Scoreboard({ items }: { items: Finding[] }) {
  return (
    <ol className="card scoreboard" aria-label="Summary of results">
      {items.map((f, i) => (
        <li key={f.id}>
          <div className="scoreboard-q">
            <a href={`#${f.id}`}>{f.question}</a>
            <span>
              {i + 1}. {f.area}
            </span>
          </div>
          <div className="scoreboard-answer">
            <Verdict f={f} />
          </div>
          <div className="scoreboard-numbers">
            <p>{f.card.measure}</p>
            {f.card.rows.length > 0 && (
              <dl>
                {f.card.rows.map((r) => (
                  <div key={r.label} className={r.tone}>
                    <dt>
                      <i aria-hidden="true" />
                      {r.label}
                    </dt>
                    <dd>{r.value}</dd>
                  </div>
                ))}
              </dl>
            )}
          </div>
        </li>
      ))}
    </ol>
  );
}

// The final exam: contests between what the project already had and better inputs, on six weeks
// nobody had looked at, with the rules written down first (decisions 0016 to 0018).

function UnseenSection({ d }: { d: EvalData }) {
  const u = d.unseen.data;
  const ap = (path: string) => fx(num(u, `${path}.pr_auc`), 3) + fci(pair(u, `${path}.pr_auc_ci95`), (x) => fx(x, 3));
  const rows = [
    ["Orders before a lasting move, PR-AUC", ap("frozen.all.scores.original"), ap("frozen.all.scores.v2"), "Better"],
    ["The same, trained only on earlier weeks, PR-AUC", ap("forward.all.scores.original"), ap("forward.all.scores.v2"), "Better"],
    ["Is a move coming? PR-AUC", ap("frozen.move_coming.all.scores.original_inputs"), ap("frozen.move_coming.all.scores.v2"), "Better"],
  ];
  return (
    <Section
      id="unseen"
      question="Do the improvements hold on new data?"
      title="On six untouched weeks, better inputs won"
      verdict={{ verdict: "Yes", floats: 4 }}
      state={d.unseen}
      command="see scripts/unseen_test.py"
      intro={
        <p>
          The later weeks of our data had been looked at many times, and a model picked after many looks flatters itself. So we took six weeks nobody had opened, wrote
          down the rules, fixed every model, and ran each contest once.
        </p>
      }
      figures={
        <div className="eval-wide">
          <ResultTable
            caption={`Before and after, 4 September to 14 October 2026 (tested ${fdate(str(u, "generated_at"))}). The second row covers 1 to 14 October. Brackets hold 95% intervals.`}
            cols={[{ h: "Contest" }, { h: "Before", num: true }, { h: "New", num: true }, { h: "Outcome" }]}
            rows={rows}
          />
        </div>
      }
      detail={
        <p className="eval-text">
          The recipes were chosen on October and November 2026 and committed before the new weeks were scored. A new order model counted as better only if its whole 95% interval of
          improvement was above zero in both tests: once trained on later weeks, once trained only on earlier ones.
        </p>
      }
      limits={
        <Limits
          doc="docs/decisions/0016-an-untouched-test.md"
          items={[
            "These weeks are now used up. The next clean test needs data from after 12 December 2026.",
            "The site's list of unusual orders still uses the first model; the forecast on market pages uses the new one.",
            "The six weeks lie before most of the training data, so the first test is on unseen data but is not a forecast. The second one is.",
          ]}
        />
      }
    />
  );
}

// A check of the data itself: five stretches without trades in 2024 turned out to be a clock that
// ran slow (decision 0020). The chart is the whole story: it falls behind, then jumps back.

const span = (s: number | null): string => (s === null ? "n/a" : s < 90 ? `${Math.round(s)} seconds` : s < 5400 ? `${Math.round(s / 60)} minutes` : `${(s / 3600).toFixed(1)} hours`);

function ClockSection({ state }: { state: ApiState<Json> }) {
  const c = state.data;
  const points = list(c, "clock") as unknown as [number, number][];
  const worst = num(c, "shift_max_s");
  const row = (name: string, key: string) => [name, span(num(c, `${key}.median_s`)), span(num(c, `${key}.p99_s`)), span(num(c, `${key}.max_s`))];
  return (
    <Section
      id="clock"
      question="Can the data's own clock be trusted?"
      title={`The public dataset's 2024 clock ran up to ${span(worst)} slow, and the blockchain gave the right time back`}
      verdict={{ verdict: "Not in 2024", floats: 1 }}
      state={state}
      command="fix-block-times"
      intro={
        <p>
          Five stretches of 2024 seemed to have no trades for 7 to 12 hours. No trade was missing: the blocks on both sides of each gap are neighbours. Where the dataset had no block time it had
          assumed 2 seconds per block. Real blocks took a little longer, so its clock fell behind for days and then jumped. We read the real times from the chain, corrected {fint(num(c, "trades"))}{" "}
          trades and computed every result it touches again.
        </p>
      }
      figures={
        <Figure
          caption="A clock that falls behind, then jumps"
          sub="The dataset's time against Polygon's own block time, October and November 2024."
          note={`${fpct(num(c, "off_over_1_h"), 0)} of the 2024 trades were dated more than an hour too early.`}
        >
          {points.length > 1 && (
            <ClockChart title="Hours the dataset's clock was behind" desc="A saw-tooth line: the clock loses hours over several days, returns to the right time in one step, and starts to lose time again." points={points} />
          )}
        </Figure>
      }
      detail={
        <ResultTable
          caption="Distance from the chain's time, on randomly chosen trades"
          cols={[{ h: "Trades" }, { h: "Typical", num: true }, { h: "99% within", num: true }, { h: "Worst", num: true }]}
          rows={[row("2024, as published", "source_error"), row("2024, corrected", "error_after"), row("2026, as published", "other_windows_error")]}
        />
      }
      limits={
        <Limits
          doc="docs/decisions/0020-real-block-times.md"
          items={[
            "Only every 250th block was asked for its time; the trades between two of them lie on a straight line, which is why a few seconds of error are left.",
            "Block numbers and the order of trades were always right, so prices, volumes and who traded first did not change.",
            "Other months of the dataset were not checked.",
          ]}
        />
      }
    />
  );
}

// The results page, what a reader judges the work by: a scoreboard of the six questions, then for
// each what was tested, how it did against a simple alternative and where it falls short, in
// pipeline order. Every number is read from the /api/eval/* endpoints at runtime; a missing file or
// field shows "n/a".
export default function EvaluationPage() {
  const d = useEvalData();
  const list = findings(d);
  const anyLoading = d.moves.loading || d.trade.loading || d.traders.loading || d.wash.loading || d.explainer.loading || d.unseen.loading || d.coming.loading || d.clock.loading || d.predictions.loading;
  const { hash } = useLocation();
  useEffect(() => {
    if (!hash || anyLoading) return;
    // Two frames: the charts above the target size themselves after their first layout.
    let frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(() => document.getElementById(hash.slice(1))?.scrollIntoView({ behavior: "instant" }));
    });
    return () => cancelAnimationFrame(frame);
  }, [hash, anyLoading]);
  const f = (id: string) => list.find((x) => x.id === id)!;

  return (
    <>
      <PageHead title="Does any of it work?">
        Nobody publishes a list of truly unusual orders or wash trades, so there are no right answers to check against. Instead, every detector is tested on
        patterns we planted, on data where nothing happened, or on a later period, and compared with the simplest method that could do the same job.{" "}
        <Link to="/guide">How these tests work</Link>.
      </PageHead>

      <Scoreboard items={list} />
      <p className="scoreboard-live">
        Also tested: <a href="#predictions">Do the live predictions come true?</a>, <a href="#unseen">Do the improvements hold on new data?</a>, <a href="#clock">Can the data's own clock be trusted?</a>
      </p>

      <JumpNav
        label="Parts of this page"
        items={[...list.map((x): [string, string] => [x.id, x.area]), ["predictions", "Predictions"], ["unseen", "Untouched weeks"], ["clock", "Wrong clock"]]}
      />
      <MarkKey />

      <MovesSection state={d.moves} finding={f("moves")} />
      <TradeSection state={d.trade} finding={f("trade-anomaly")} />
      <ForecastSection d={d} finding={f("move-coming")} />
      <TradersSection state={d.traders} finding={f("traders")} />
      <WashSection state={d.wash} finding={f("wash")} />
      <ExplainerSection state={d.explainer} finding={f("explainer")} />
      <PredictionsSection state={d.predictions} record={d.record.data} />
      <UnseenSection d={d} />
      <ClockSection state={d.clock} />

      <p className="muted eval-note eval-files">
        Evaluation files: moves {fdate(str(d.moves.data, "generated_at"))}, orders {fdate(str(d.trade.data, "generated_at"))}, traders{" "}
        {fdate(str(d.traders.data, "generated_at"))}, wash-like volume {fdate(str(d.wash.data, "generated_at"))}, explanations{" "}
        {fdate(str(d.explainer.data, "generated_at"))}.
      </p>
    </>
  );
}

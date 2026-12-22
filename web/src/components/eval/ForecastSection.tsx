import { DotIntervalChart, Figure, ReliabilityChart, type DotRow, type RelBin, type Tone } from "./charts";
import { fci, fdate, fday, fint, fpct, fx, list, num, pair, str } from "./evalutil";
import type { Finding } from "./findings";
import { Limits, ResultTable, Section } from "./Section";
import type { EvalData } from "./useEvalData";

// "Will this market's price move in the next six hours?" on the weeks nobody had looked at. Two
// files feed it: the locked test (unseen) and a later check of what the forecast knows beyond the
// timetable (coming), which is marked as made afterwards.

const QUESTIONS: [key: string, label: string][] = [
  ["any_move", "Any move"],
  ["not_the_ending", "Any move but the ending"],
  ["lasting", "A lasting move, either way"],
];
const NAMES: Record<string, string> = {
  v2: "Full model",
  without_timetable: "Full model without the timetable",
  timetable_and_price: "Timetable and price only",
  timetable: "Timetable only",
  original_inputs: "The first model's 20 inputs",
  any_move_model: "The any-move model, used for this question",
};

export default function ForecastSection({ d, finding }: { d: EvalData; finding: Finding }) {
  const u = d.unseen.data;
  const c = d.coming.data;
  const parts: DotRow[] = QUESTIONS.flatMap(([k, label]) => [
    { label, tone: "ours" as Tone, value: num(c, `${k}.scores.v2.pr_auc`), lo: num(c, `${k}.scores.v2.pr_auc_ci95.0`), hi: num(c, `${k}.scores.v2.pr_auc_ci95.1`) },
    { label: `${label}, guessing`, tone: "base" as Tone, value: num(c, `${k}.base_rate`) },
  ]);
  const bins: RelBin[] = list(u, "frozen.move_coming.calibration.bins")
    .map((b) => ({ pred: num(b, "mean_pred") ?? NaN, obs: num(b, "observed") ?? NaN, n: num(b, "n") ?? 0 }))
    .filter((b) => b.obs > 0);
  const rows = QUESTIONS.flatMap(([q, label]) =>
    Object.keys(NAMES)
      .filter((k) => num(c, `${q}.scores.${k}.pr_auc`) !== null)
      .map((k) => [
        label,
        NAMES[k],
        fx(num(c, `${q}.scores.${k}.pr_auc`), 3) + fci(pair(c, `${q}.scores.${k}.pr_auc_ci95`), (x) => fx(x, 3)),
        fx(num(c, `${q}.base_rate`), 3),
        fx(num(c, `${q}.scores.${k}.roc_auc`), 3),
      ]),
  );
  const alarm = (split: string, k: string) => num(u, `${split}.move_coming.v2_alarm.${k}`);
  return (
    <Section
      id="move-coming"
      finding={finding}
      state={{ data: c && u, loading: d.coming.loading || d.unseen.loading, error: d.coming.error ?? d.unseen.error }}
      command="see scripts/unseen_test.py and scripts/move_coming_check.py"
      figures={
        <>
          <Figure caption="Endings are easy to see coming, sudden jumps are not" sub="The same inputs, asked three questions. Blue is the model, grey is what guessing would score.">
            <DotIntervalChart
              title="Ranking quality by question"
              desc={parts.map((r) => `${r.label}: ${fx(r.value)}`).join("; ") + "."}
              rows={parts}
              xLabel="Ranking quality (PR-AUC), 1 is perfect"
              fmt={(x) => x.toFixed(2)}
              xMax={1}
            />
          </Figure>
          <Figure caption="When it says 80%, it means about 80%" sub="Each dot is a group of orders on the untouched weeks; a bigger dot holds more. On the dashed line, what was predicted is what happened.">
            <ReliabilityChart title="Predicted against observed rate" desc={`${bins.length} groups of orders by predicted chance; dots on the diagonal mean the predictions can be taken at face value.`} bins={bins} />
          </Figure>
        </>
      }
      detail={
        <>
          <p className="eval-text">
            <strong>What we tested.</strong> For {fint(num(u, "frozen.all.orders"))} orders in {fint(num(u, "frozen.all.markets"))} markets, from {fday(str(u, "frozen.from"))} to{" "}
            {fday(str(u, "frozen.to"))}: does a move of any kind start in this market within six hours? The model sees 65 inputs known at that moment, about the market, its
            sister markets, the order and the wallet. It was fixed before these weeks were opened, and run on them once. A second version, trained only on earlier weeks,
            was tested on 1 to 14 October. <strong>What we found.</strong> At the chosen alarm level it was right {fpct(alarm("frozen", "precision"), 0)} of the time and caught{" "}
            {fpct(alarm("frozen", "recall"), 0)}; the second version {fpct(alarm("forward", "precision"), 0)} and {fpct(alarm("forward", "recall"), 0)}.
          </p>
          <ResultTable
            caption={`Move forecast on the untouched weeks; 95% intervals resample markets (checked ${fdate(str(c, "generated_at"))})`}
            cols={[{ h: "Question" }, { h: "Model" }, { h: "PR-AUC", num: true }, { h: "Guessing", num: true }, { h: "ROC-AUC", num: true }]}
            rows={rows}
          />
        </>
      }
      limits={
        <Limits
          doc="docs/decisions/0016-an-untouched-test.md"
          items={[
            "The moves come from our own detector, so a move it misses or invents counts here too.",
            "It says that a move is near, not which way it goes. It is not a trading signal.",
            "The comparison with the timetable, and the questions without market endings, were added after the test. They describe the model; they did not choose it.",
            "Planned end times are known only for markets that carry a date in their name.",
            "The first test looks backwards in time: the model was trained on later weeks. The second version, trained only on the past, did about as well.",
          ]}
        />
      }
    />
  );
}

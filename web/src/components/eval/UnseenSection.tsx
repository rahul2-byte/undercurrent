import { useApi } from "../../useApi";
import { fci, fdate, fpct, fx, num, pair, str } from "./evalutil";
import { Limits, ResultTable, Section } from "./Section";
import type { EvalData, Json } from "./useEvalData";

// The final exam: four contests between what the project already had and something new, on six weeks
// nobody had looked at, with the rules written down first (decisions 0016 to 0018). Two of the four
// new versions were turned down, and the table says so.

export default function UnseenSection({ d }: { d: EvalData }) {
  const u = d.unseen.data;
  const moves = useApi<Json>("/api/eval/move-variant").data;
  const traders = useApi<Json>("/api/eval/trader-ranking").data;
  const ap = (path: string) => fx(num(u, `${path}.pr_auc`), 3) + fci(pair(u, `${path}.pr_auc_ci95`), (x) => fx(x, 3));
  const rank = "unseen.result.rankings";
  const gap = (k: string) => fx(num(traders, `${rank}.${k}.gap_edge.value`)) + fci(pair(traders, `${rank}.${k}.gap_edge.ci95`), (x) => fx(x));
  const found = (k: string) => fpct(num(moves, `unseen.recall.all.recall.${k}`));
  const rows = [
    ["Orders before a lasting move, PR-AUC", ap("frozen.all.scores.original"), ap("frozen.all.scores.v2"), "Better"],
    ["The same, trained only on earlier weeks, PR-AUC", ap("forward.all.scores.original"), ap("forward.all.scores.v2"), "Better"],
    ["Is a move coming? PR-AUC", ap("frozen.move_coming.all.scores.original_inputs"), ap("frozen.move_coming.all.scores.v2"), "Better"],
    ...(moves ? [["Planted price jumps found", found("current"), found("variant"), "Turned down: more false alarms"]] : []),
    ...(traders
      ? [["Later lead of the top tenth of traders, log-odds", gap("hit_rate"), gap("gbm_d3_rank"), "Turned down: it mostly learned the price they buy at"]]
      : []),
  ];
  return (
    <Section
      id="unseen"
      question="Do the improvements hold on new data?"
      title="On six untouched weeks, better inputs won and two clever ideas were turned down"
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
          improvement was above zero in both tests: once trained on later weeks, once trained only on earlier ones. A new move detector also had to keep its lasting false alarms level, and it did
          not. A learned trader ranking did beat the old ones, but most of its lead came from the prices wallets buy at: ranking by those alone already beats our own score. It would have rewarded the wrong thing.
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

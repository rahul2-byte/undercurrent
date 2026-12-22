import { fmtUtc } from "../../format";
import { useApi } from "../../useApi";
import { at, fdate, fint, fpct, fx, list, num, str } from "./evalutil";
import { Limits, ResultTable, Section } from "./Section";
import type { Json } from "./useEvalData";

// The live layer: does the engine give the batch jobs' results, what would a user have seen, does
// the chain follower reproduce the dataset (live_eval.json, chain_eval.json), and has recent data
// drifted from the training period (drift.json). Each part shows only if its file exists.

const secs = (s: number | null) => (s === null ? "n/a" : s < 120 ? `${Math.round(s)} s` : `${(s / 60).toFixed(0)} min`);
const yes = (v: unknown) => (v === true ? "identical" : v === false ? "DIFFERENT" : "n/a");

function ReplayAndChain() {
  const live = useApi<Json>("/api/eval/live");
  const chain = useApi<Json>("/api/eval/chain");
  const d = live.data;
  const c = chain.data;
  const m = "parity.moves_chain_mode";
  const a = "alerts.chain";
  const total = num(d, `${a}.alerts_total.move`);
  const share = (k: string) => {
    const n = num(d, `${a}.${k}`);
    return n === null || !total ? "n/a" : fpct(n / total, 0);
  };
  return (
    <Section
      id="live"
      question="Do the live detectors match the offline ones?"
      title="Live, the detectors give the same results, but first guesses often change"
      verdict={{ verdict: "Works as designed", floats: 4 }}
      state={live}
      command="eval-live"
      intro={
        <>
      <p>
        <strong>What we tested.</strong> Four days of past trades ({fint(num(d, "speed.fills"))} fills) were fed to the live engine block by
        block and compared with the batch jobs on the same days. <strong>What we found.</strong> It finds the batch moves and order scores,
        and processes fills {fint(num(d, "speed.speed_margin_over_live"))} times faster than they arrive. A move alert is provisional: it
        is often moved to a later swing or withdrawn, and whether it held is unknown for 6 hours.
      </p>
        </>
      }
      detail={
        <>
      <ResultTable
        caption={`Live engine against the batch jobs, replay (generated ${fdate(str(d, "generated_at"))})`}
        cols={[{ h: "Check" }, { h: "Result", num: true }]}
        rows={[
          ["Batch moves found (recall, all markets)", `${fpct(num(d, `${m}.batch_recall`))} of ${fint(num(d, `${m}.batch_moves`))}`],
          ["Live move alerts that are batch moves", fpct(num(d, `${m}.live_precision`))],
          ["Same kind, where final", fpct(num(d, `${m}.kind_agreement`))],
          ["Orders scored within 0.000001 of the batch score", fpct(num(d, "parity.scores.score_a_share_within_1e6"), 3)],
          ["Batch wash-like USD also flagged live", fpct(num(d, "parity.wash.share_of_batch_wash_also_flagged_live"))],
          ["Alerts before a cut, after changing all later trades", yes(at(d, "later_trades.alerts_created_before_cut_identical"))],
          ["Alerts after a kill and restart", yes(at(d, "crash.alerts_identical"))],
        ]}
      />
      <ResultTable
        caption="What a user would have seen"
        cols={[{ h: "Measure" }, { h: "Value", num: true }]}
        rows={[
          ["Move alerts ending as a lasting move (information)", fpct(num(d, `${a}.final_kind_share.information`), 0)],
          ["... reverted", fpct(num(d, `${a}.final_kind_share.reverted`), 0)],
          ["... the market resolving", fpct(num(d, `${a}.final_kind_share.resolution`), 0)],
          ["Move alerts restarted at a later swing", share("move_alerts_joined_to_a_later_swing")],
          ["Move alerts withdrawn", share("move_alerts_withdrawn")],
          ["Delay to a move alert, median / 90th percentile", `${secs(num(d, `${a}.move_detection_delay_s.median`))} / ${secs(num(d, `${a}.move_detection_delay_s.p90`))}`],
          ["Delay to an unusual-order alert, median", secs(num(d, `${a}.order_alert_delay_s.median`))],
          ["Delay to a wash-like alert, median", secs(num(d, `${a}.wash_alert_delay_s.median`))],
        ]}
      />
      {c ? (
        <ResultTable
          caption={`Chain follower: Polygon logs against the dataset (generated ${fdate(str(c, "generated_at"))})`}
          cols={[{ h: "Check" }, { h: "Result", num: true }]}
          rows={[
            ["Fills matched", `${fint(num(c, "parity.matched"))} of ${fint(num(c, "parity.dataset_rows"))} (${fint(num(c, "parity.missing"))} missing, ${fint(num(c, "parity.extra"))} extra)`],
            ["Market titles read from the chain, equal to the dataset", `${fint(num(c, "names.oracle_titles.title_equal"))} of ${fint(num(c, "names.oracle_titles.compared"))}`],
            ["Following the head: delay behind the chain, median / 95th percentile", `${secs(num(c, "live.lag_seconds.median"))} / ${secs(num(c, "live.lag_seconds.p95"))} (${fx(num(c, "live.minutes"), 0)} minutes)`],
            ["Fills per minute at the head", fint(num(c, "live.fills_per_minute"))],
          ]}
        />
      ) : (
        !chain.loading && <p className="state">Chain follower check not available. Run `uv run undercurrent chain-check`.</p>
      )}
        </>
      }
      limits={
      <Limits
        doc="docs/methods/live.md"
        items={[
          "Market names and the choice of markets come from a later snapshot, so the replay is not free of hindsight.",
          "Four consecutive days; the detectors' settings were chosen on data that includes them.",
          "A live run that starts at the head of the chain lacks the days since the archive ends, so early alerts are marked limited history.",
          "Unusual orders do not predict price moves, live or not.",
        ]}
      />
      }
    />
  );
}

function Drift() {
  const state = useApi<Json>("/api/eval/drift");
  const d = state.data;
  const drifted = at(d, "verdict.drifted");
  const metrics = list(d, "metrics") as Json[];
  const ratio = (m: Json) => (num(m, "value") ?? 0) / (num(m, "threshold") || 1);
  const shown = [...metrics].sort((x, y) => ratio(y) - ratio(x)).slice(0, 10);
  const day = (path: string) => {
    const ts = num(d, path);
    return ts === null ? "n/a" : fmtUtc(ts).slice(0, 10);
  };
  return (
    <Section
      id="drift"
      question="Has the data drifted?"
      title={drifted === true ? "Recent data no longer looks like the training data" : drifted === false ? "Recent data still looks like the training data" : "Has the data drifted?"}
      verdict={{ verdict: drifted === true ? "Differs" : drifted === false ? "Normal variation" : "Not judged", floats: drifted === true ? 1 : drifted === false ? 4 : null }}
      state={state}
      command="check-drift"
      intro={
        <>
      <p>
        <strong>What we tested.</strong> Run {str(d, "run") ?? "n/a"} ({str(d, "source") ?? "n/a"}, {day("recent.from_ts")} to{" "}
        {day("recent.to_ts")}, {fint(num(d, "recent.orders"))} sampled orders) against the training period, measure by measure (PSI, the
        population stability index: 0 means the same distribution). <strong>Result.</strong> {fint(num(d, "verdict.flagged"))} of{" "}
        {fint(num(d, "verdict.metrics_checked"))} measures are above their threshold; a normal window of the same length had at most{" "}
        {fint(num(d, "verdict.normal_max"))}. {str(d, "rule")}
      </p>
        </>
      }
      detail={
        <>
      <ResultTable
        caption={`The measures furthest above or closest to their threshold (generated ${fdate(str(d, "generated_at"))})`}
        cols={[{ h: "Measure" }, { h: "Value", num: true }, { h: "Threshold", num: true }, { h: "Flagged" }]}
        rows={shown.map((m) => [
          str(m, "name") ?? "n/a",
          fx(num(m, "value"), 3),
          fx(num(m, "threshold"), 3),
          at(m, "flagged") === true ? "yes" : "no",
        ])}
      />
      <ResultTable
        caption="Market mix: share of sampled orders"
        cols={[{ h: "Category" }, { h: "Training", num: true }, { h: "Recent", num: true }]}
        rows={(list(d, "market_mix") as Json[]).map((m) => [str(m, "category") ?? "n/a", fpct(num(m, "reference")), fpct(num(m, "recent"))])}
      />
        </>
      }
      limits={
      <Limits doc="docs/methods/live.md" items={list(d, "limits") as string[]} />
      }
    />
  );
}

export default function LiveSection() {
  return (
    <>
      <ReplayAndChain />
      <Drift />
    </>
  );
}

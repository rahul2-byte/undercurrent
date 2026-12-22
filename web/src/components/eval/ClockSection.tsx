import type { ApiState } from "../../useApi";
import { ClockChart, Figure } from "./charts";
import { fint, fpct, list, num } from "./evalutil";
import { Limits, ResultTable, Section } from "./Section";
import type { Json } from "./useEvalData";

// A check of the data itself: five stretches without trades in 2024 turned out to be a clock that
// ran slow (decision 0020). The chart is the whole story: it falls behind, then jumps back.

const span = (s: number | null): string => (s === null ? "n/a" : s < 90 ? `${Math.round(s)} seconds` : s < 5400 ? `${Math.round(s / 60)} minutes` : `${(s / 3600).toFixed(1)} hours`);

export default function ClockSection({ state }: { state: ApiState<Json> }) {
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

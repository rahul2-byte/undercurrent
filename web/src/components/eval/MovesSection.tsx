import { DotIntervalChart, Figure, GroupedColumns } from "./charts";
import { fci, fdate, fpct, fpp, frate, fint, num, pair, at, str } from "./evalutil";
import { Limits, ResultTable, Section } from "./Section";
import type { Json } from "./useEvalData";
import type { ApiState } from "../../useApi";

function perDay(d: Json | null, path: string, daysPath: string): number | null {
  const a = num(d, path);
  const b = num(d, daysPath);
  return a === null || b === null || b === 0 ? null : a / b;
}

export default function MovesSection({ state }: { state: ApiState<Json> }) {
  const d = state.data;
  const buckets = Object.keys((at(d, "injection.recall_by_logit_size") as object) ?? {});
  const rec = (b: string, who: "ours" | "baseline", k: "recall" | "ci95") =>
    k === "recall" ? num(d, `injection.recall_by_logit_size.${b}.${who}.recall`) : pair(d, `injection.recall_by_logit_size.${b}.${who}.ci95`);
  const ppBuckets = Object.keys((at(d, "injection.recall_by_realised_pp") as object) ?? {});

  const nullInfo = perDay(d, "alarm_rates.null.ours_by_kind.information", "alarm_rates.null.market_days");
  const realInfo = perDay(d, "alarm_rates.real.ours_by_kind.information", "alarm_rates.real.market_days");
  const dir = "resolution_direction";

  const rows: string[][] = [
    [
      `Recall of injected jumps, all (n = ${fint(num(d, "injection.recall_overall.ours.n"))})`,
      fpct(num(d, "injection.recall_overall.ours.recall")) + fci(pair(d, "injection.recall_overall.ours.ci95"), (x) => fpct(x)),
      fpct(num(d, "injection.recall_overall.baseline.recall")) + fci(pair(d, "injection.recall_overall.baseline.ci95"), (x) => fpct(x)),
    ],
    ...(buckets.length
      ? [buckets[0], buckets[buckets.length - 1]].map((b) => [
          `Recall, jumps of ${b} logit`,
          fpct(rec(b, "ours", "recall") as number | null) + fci(rec(b, "ours", "ci95") as [number, number] | null, (x) => fpct(x)),
          fpct(rec(b, "baseline", "recall") as number | null),
        ])
      : []),
    ...(ppBuckets.length
      ? [[
          `Recall, realised size ${ppBuckets[0]}`,
          fpct(num(d, `injection.recall_by_realised_pp.${ppBuckets[0]}.ours.recall`)),
          fpct(num(d, `injection.recall_by_realised_pp.${ppBuckets[0]}.baseline.recall`)),
        ]]
      : []),
    [
      "Instant steps: start found on the exact trade",
      fpct(num(d, "injection.start_error_instant_steps.seconds_ours.share_exact")),
      fpct(num(d, "injection.start_error_instant_steps.seconds_baseline.share_exact")),
    ],
    [
      "Start error, median absolute (s), all hits",
      fint(num(d, "injection.start_error_seconds.ours.median_abs")),
      fint(num(d, "injection.start_error_seconds.baseline.median_abs")),
    ],
    [
      "False alarms per market-day, real data (includes real news)",
      `${frate(num(d, "alarm_rates.real.ours_per_market_day"))} all kinds, ${frate(realInfo)} information`,
      frate(num(d, "alarm_rates.real.baseline_per_market_day")),
    ],
    [
      "False alarms per market-day, no-jump null",
      `${frate(num(d, "alarm_rates.null.ours_per_market_day"))} all kinds, ${frate(nullInfo)} information`,
      frate(num(d, "alarm_rates.null.baseline_per_market_day")),
    ],
    [
      "Moves pointing toward the eventual winner",
      `${fpct(num(d, `${dir}.ours_information.observed`))}${fci(pair(d, `${dir}.ours_information.ci95_by_market`), (x) => fpct(x))} (information moves)`,
      `${fpct(num(d, `${dir}.baseline_all.observed`))} (all moves)`,
    ],
    [
      "Excess over random same-length windows (placebo)",
      `${fpp(num(d, `${dir}.ours_information.placebo.excess_over_placebo`))}${fci(pair(d, `${dir}.ours_information.placebo.excess_ci95_by_market`), (x) => fpp(x))}`,
      "n/a (not run)",
    ],
    [
      "Same, moves ending over 24 h before the last trade",
      `${fpp(num(d, `${dir}.ours_information_24h_before_end.placebo.excess_over_placebo`))}${fci(pair(d, `${dir}.ours_information_24h_before_end.placebo.excess_ci95_by_market`), (x) => fpp(x))}`,
      "n/a (not run)",
    ],
  ];

  const recallSeries = [
    {
      name: "Detector",
      tone: "ours" as const,
      values: buckets.map((b) => rec(b, "ours", "recall") as number | null),
      lo: buckets.map((b) => (rec(b, "ours", "ci95") as [number, number] | null)?.[0] ?? null),
      hi: buckets.map((b) => (rec(b, "ours", "ci95") as [number, number] | null)?.[1] ?? null),
    },
    {
      name: "Baseline: 10 points in 30 min",
      tone: "base" as const,
      values: buckets.map((b) => rec(b, "baseline", "recall") as number | null),
      lo: buckets.map((b) => (rec(b, "baseline", "ci95") as [number, number] | null)?.[0] ?? null),
      hi: buckets.map((b) => (rec(b, "baseline", "ci95") as [number, number] | null)?.[1] ?? null),
    },
  ];

  return (
    <Section
      id="moves"
      title="1. Price moves"
      verdict="Fewer false alarms, same recall"
      tone="mixed"
      state={state}
      command="detect-moves"
    >
      <p className="eval-text">
        <strong>What we tested.</strong> There are no labelled moves, so we injected {fint(num(d, "injection.n_injections"))} jumps of
        known size into real price series and asked how many the detector finds, how exactly it dates them, and how often it fires
        when nothing happened (a no-jump copy of each series). The baseline is a fixed rule: a change of 10 points within 30 minutes.{" "}
        <strong>What we found.</strong> Overall recall is {fpct(num(d, "injection.recall_overall.ours.recall"))} for the detector and{" "}
        {fpct(num(d, "injection.recall_overall.baseline.recall"))} for the baseline, so it is not better at finding jumps. It is better
        at small jumps and at dating a jump to the exact trade, and it fires {frate(nullInfo)} information moves per market-day on the
        no-jump null against {frate(num(d, "alarm_rates.null.baseline_per_market_day"))} for the baseline. The weak spot is mid-sized jumps,
        where the baseline is as good or better. Moves of the kind we label information point toward the eventual winner{" "}
        {fpct(num(d, `${dir}.ours_information.observed`))} of the time, which is above what random windows give; that is a sanity
        check, not evidence that anyone knew anything.
      </p>
      <ResultTable
        caption={`Moves: detector vs baseline (evaluation markets only; generated ${fdate(str(d, "generated_at"))}). Intervals are 95%.`}
        cols={[{ h: "Measure" }, { h: "Detector", num: true }, { h: "Baseline", num: true }]}
        rows={rows}
      />
      <div className="eval-figs">
        <Figure caption="Recall by injected jump size">
          <GroupedColumns
            title="Recall of injected jumps by size, detector and baseline"
            desc={`Recall by injected jump size in logit units. ${buckets.map((b) => `${b}: detector ${fpct(rec(b, "ours", "recall") as number | null)}, baseline ${fpct(rec(b, "baseline", "recall") as number | null)}`).join("; ")}.`}
            categories={buckets}
            series={recallSeries}
            xLabel="Injected jump size (logit units; 0.4 is about 10 points near 50%)"
            yLabel="Share of jumps found"
            fmt={(x) => `${Math.round(x * 100)}%`}
            yMax={1}
          />
        </Figure>
        <Figure caption="False alarms on data with no jumps">
          <GroupedColumns
            title="False alarms per market-day"
            desc={`Alarms per market-day. Real data: detector ${frate(num(d, "alarm_rates.real.ours_per_market_day"))}, baseline ${frate(num(d, "alarm_rates.real.baseline_per_market_day"))}. No-jump null: detector ${frate(num(d, "alarm_rates.null.ours_per_market_day"))}, information-only ${frate(nullInfo)}, baseline ${frate(num(d, "alarm_rates.null.baseline_per_market_day"))}.`}
            categories={["Real data (includes real news)", "No-jump null"]}
            series={[
              { name: "Detector, information", tone: "ours", values: [realInfo, nullInfo] },
              { name: "Detector, all kinds", tone: "dim", values: [num(d, "alarm_rates.real.ours_per_market_day"), num(d, "alarm_rates.null.ours_per_market_day")] },
              { name: "Baseline", tone: "base", values: [num(d, "alarm_rates.real.baseline_per_market_day"), num(d, "alarm_rates.null.baseline_per_market_day")] },
            ]}
            xLabel="Series tested"
            yLabel="Alarms per market-day (lower is better)"
            fmt={(x) => x.toFixed(2)}
          />
        </Figure>
        <Figure caption="Share of moves pointing toward the eventual winner">
          <DotIntervalChart
            title="Resolution-direction check"
            desc="Share of moves that point toward the market's eventual winner, with the random-window placebo for comparison."
            rows={[
              { label: "Detector, information moves", value: num(d, `${dir}.ours_information.observed`), lo: pair(d, `${dir}.ours_information.ci95_by_market`)?.[0], hi: pair(d, `${dir}.ours_information.ci95_by_market`)?.[1] },
              { label: "Random windows (placebo)", value: num(d, `${dir}.ours_information.placebo.share`), lo: pair(d, `${dir}.ours_information.placebo.ci95_by_market`)?.[0], hi: pair(d, `${dir}.ours_information.placebo.ci95_by_market`)?.[1], tone: "base" },
              { label: "Baseline, all moves", value: num(d, `${dir}.baseline_all.observed`), lo: pair(d, `${dir}.baseline_all.ci95_by_market`)?.[0], hi: pair(d, `${dir}.baseline_all.ci95_by_market`)?.[1], tone: "base" },
            ]}
            xLabel="Share of moves toward the eventual winner (50% = coin flip)"
            fmt={(x) => `${Math.round(x * 100)}%`}
            ref={{ value: 0.5, label: "coin flip" }}
            xMin={0.4}
            xMax={0.8}
          />
        </Figure>
      </div>
      <p className="muted eval-note">
        Intervals resample markets, not moves. Recall intervals treat injections as independent, so read them as somewhat optimistic.
        {` Injections cover ${fint(num(d, "injection.n_markets_with_injections"))} markets.`}
      </p>
      <Limits
        doc="docs/methods/moves.md"
        items={[
          "Recall needs a tradable site: jumps after a quiet gap have no valid reference price and are missed.",
          "Sports and in-play markets swing both ways, so many of their moves are labelled reverted by construction.",
          "The injection shifts a real series by a constant: it tests the price side only, not the trade flow that would accompany a real jump.",
          "Only older, more liquid markets (at least four days of trading) are evaluated; most short-lived markets are not.",
          "Two data windows, one election and one calm period, and no out-of-time test.",
          "Part of the direction check is late-market behaviour: the excess shrinks for moves far from resolution.",
        ]}
      />
    </Section>
  );
}

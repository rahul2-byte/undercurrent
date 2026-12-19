import { DotIntervalChart, Figure, type DotRow } from "./charts";
import { fci, fdate, fint, fpct, fx, list, num, pair, str } from "./evalutil";
import type { Finding } from "./findings";
import { Limits, ResultTable, Section } from "./Section";
import type { Json } from "./useEvalData";
import type { ApiState } from "../../useApi";
import { fmtUsd } from "../../format";

const usd = (x: number | null) => (x === null ? "n/a" : fmtUsd(x));

function row(d: Json | null, label: string, path: string, tone: DotRow["tone"] = "ours"): DotRow {
  const ci = pair(d, `${path}.ci95`);
  return { label, value: num(d, `${path}.rate`), lo: ci?.[0] ?? null, hi: ci?.[1] ?? null, tone };
}

export default function WashSection({ state, finding }: { state: ApiState<Json>; finding: Finding }) {
  const d = state.data;
  const R = "real_data.by_group";
  const groups = [
    { k: "all", l: "All markets" },
    { k: "focus", l: "Focus markets" },
    { k: "non_focus", l: "Short-horizon (non-focus) markets" },
  ];
  const realRows = groups.map((g) => [
    g.l,
    fint(num(d, `${R}.${g.k}.markets`)),
    usd(num(d, `${R}.${g.k}.reported_usd`)),
    usd(num(d, `${R}.${g.k}.wash_usd`)),
    fpct(num(d, `${R}.${g.k}.wash_share`), g.k === "non_focus" ? 4 : 2),
  ]);
  for (const [k, l] of [["election_2024", "Election 2024 window"], ["recent_2026", "Recent 2026 window"]] as const) {
    realRows.push([l, "", "", "", fpct(num(d, `real_data.wash_share_by_window.${k}`), 2)]);
  }

  const inj = (label: string, path: string, tone?: DotRow["tone"]) => row(d, label, `injection.${path}`, tone);

  const recallRows: string[][] = [
    ["Self-matched fills", "injection.recall.self_matched"],
    ["Rings of 3 to 6 wallets", "injection.recall.ring"],
    ["Pair round trips, all variants", "injection.recall.pair_round_trip"],
    ["Pair round trips, 2 to 12 h between legs, 1 h window", "injection.recall.pair_round_trip_slow_2_12h_1h_tier"],
    ["Pair round trips, 2 to 12 h between legs, 24 h window", "injection.recall.pair_round_trip_slow_2_12h_24h_tier"],
    ["Decoy: two market makers with net inventory", "injection.decoys_false_positive.decoy_mm_pair_inventory"],
    ["Decoy: market-maker group with customer flow", "injection.decoys_false_positive.decoy_mm_group_inventory"],
    ["Decoy: market maker facing many customers", "injection.decoys_false_positive.decoy_mm_intermediary"],
  ].map(([l, p]) => [
    l,
    fint(num(d, `${p}.n`)),
    fpct(num(d, `${p}.rate`)) + fci(pair(d, `${p}.ci95`), (x) => fpct(x, 0)),
  ]);

  const shiftRate = num(d, "link_null.circular_shift_null.false_link_rate_per_candidate");
  const nums = (path: string): number[] => list(d, path).filter((x): x is number => typeof x === "number");
  const nullRows = [
    ["Permutation within market-day", "link_null.permutation_null"],
    ["Circular shift per wallet and market-day", "link_null.circular_shift_null"],
  ].map(([l, p]) => {
    const cand = (nums(`${p}.candidates_per_replicate`)).map((x) => fint(x)).join(" / ");
    const sig = (nums(`${p}.significant_per_replicate`)).map((x) => fint(x)).join(" / ");
    const rate = num(d, `${p}.false_link_rate_per_candidate`);
    return [l, cand || "n/a", sig || "n/a", rate === null ? "n/a" : rate === 0 ? "0" : rate.toExponential(1)];
  });
  nullRows.unshift(["Real data", fint(num(d, "link_null.real_candidates")), fint(num(d, "link_null.real_significant")), ""]);

  return (
    <Section
      id="wash"
      area="4. Wash-like volume"
      finding={finding}
      state={state}
      command="detect-wash"
      figures={
        <>
          <Figure caption="It finds most planted patterns, unless the legs are hours apart" sub="Share of planted wash patterns found. Higher is better.">
            <DotIntervalChart
              title="Share of planted wash patterns found"
              desc="Recall on synthetic patterns planted in real markets, with 95% intervals."
              rows={[
                inj("Self-matched", "recall.self_matched"),
                inj("Rings, 3 to 6 wallets", "recall.ring"),
                inj("Round trips, all", "recall.pair_round_trip"),
                inj("Slow round trips, 1 h window", "recall.pair_round_trip_slow_2_12h_1h_tier", "dim"),
                inj("Slow round trips, 24 h window", "recall.pair_round_trip_slow_2_12h_24h_tier", "dim"),
              ]}
              xLabel="Share of planted patterns found"
              fmt={(x) => `${Math.round(x * 100)}%`}
              xMax={1}
            />
          </Figure>
          <Figure
            caption="Two market makers trading with each other can fool it"
            sub="Share of planted look-alikes wrongly flagged. Lower is better."
            note={<>When the timing between wallets is shuffled, the linked-wallet test still reports {fx(shiftRate === null ? null : shiftRate * 1e5, 1)} false links per 100,000 candidate pairs.</>}
          >
            <DotIntervalChart
              title="Share of market-maker look-alikes wrongly flagged"
              desc="False-positive rate on planted patterns that imitate legitimate market making, with 95% intervals."
              rows={[
                inj("Two market makers", "decoys_false_positive.decoy_mm_pair_inventory", "hatch"),
                inj("Maker group and customers", "decoys_false_positive.decoy_mm_group_inventory", "hatch"),
                inj("One maker, many customers", "decoys_false_positive.decoy_mm_intermediary", "hatch"),
              ]}
              xLabel="Share of look-alikes flagged"
              fmt={(x) => `${(x * 100).toFixed(x > 0 && x < 0.1 ? 1 : 0)}%`}
              xMax={0.15}
            />
          </Figure>
        </>
      }
      detail={
        <>
      <p className="eval-text">
        <strong>What we tested.</strong> Wash-like trading is volume where the same tokens pass back and forth between a few wallets so
        that nobody's risk changes. There are no labels, so we planted {fint(num(d, "injection.n_patterns"))} synthetic patterns (self-matched fills,
        pair round trips, rings) with fresh wallets in {fint(num(d, "injection.n_markets"))} real markets, added look-alikes that should{" "}
        <em>not</em> be flagged (market makers), and measured how often the linked-wallet test fires on data where the alignment between wallets was
        destroyed on purpose. <strong>What we found.</strong> On real data {fpct(num(d, `${R}.all.wash_share`), 2)} of reported volume ({usd(num(d, `${R}.all.wash_usd`))} of{" "}
        {usd(num(d, `${R}.all.reported_usd`))}) is wash-like by our conservative rule, almost all of it in a few long-dated markets and mostly in the 2024 election window
        ({fpct(num(d, "real_data.wash_share_by_window.election_2024"))} against {fpct(num(d, "real_data.wash_share_by_window.recent_2026"), 2)} in late 2026).
        The detector finds {fpct(num(d, "injection.recall.ring.rate"), 0)} of planted rings and {fpct(num(d, "injection.recall.pair_round_trip.rate"), 0)} of pair round trips, but
        it also flags {fpct(num(d, "injection.decoys_false_positive.decoy_mm_pair_inventory.rate"))} of two-market-maker decoys. That decoy rate is the weak spot, and
        precision on real data is not measured: the {fint(num(d, "review_set.rows"))}-row human review set is exported but unlabelled. So the share is "wash-like by this rule", not a measured
        wash rate. The linked-wallet test produced no false links under the permutation null and {fint(num(d, "link_null.circular_shift_null.significant_per_replicate.0"))} to{" "}
        {fint(num(d, "link_null.circular_shift_null.significant_per_replicate.1"))} under the stricter shift null, against {fint(num(d, "link_null.real_significant"))} found.
      </p>
      <ResultTable
        caption={`Real data: reported vs wash-like volume (generated ${fdate(str(d, "generated_at"))}). "Wash-like" describes a pattern in fills, never intent.`}
        cols={[{ h: "Slice" }, { h: "Markets", num: true }, { h: "Reported", num: true }, { h: "Wash-like", num: true }, { h: "Share", num: true }]}
        rows={realRows}
      />
      <ResultTable
        caption={`Injection test: found = at least 50% of the pattern's volume flagged (seed fixed; background flagged share before injection ${fpct(num(d, "injection.background_flagged_share_before_injection"), 2)}). Decoys: lower is better.`}
        cols={[{ h: "Pattern" }, { h: "Planted", num: true }, { h: "Found (95% CI)", num: true }]}
        rows={recallRows}
      />
      <ResultTable
        caption="Linked-wallet test on null copies of the data: significant pairs here are false links by construction"
        cols={[
          { h: "Data" },
          { h: "Candidate pairs", num: true },
          { h: "Significant pairs", num: true },
          { h: "False-link rate per candidate", num: true },
        ]}
        rows={nullRows}
      />
        </>
      }
      limits={
      <Limits
        doc="docs/methods/wash.md"
        items={[
          "Precision on real data is unmeasured: the human review labels are pending, so the volume share is wash-like by this rule, not a wash rate.",
          "Legitimate market makers can look like round trips; the decoy rate above is the honest cost of a flow-based rule.",
          "No funding links: wallets of one owner that never trade together are invisible, and a link is correlation, not ownership.",
          "Recall is for our own planted patterns only; rings across a UTC midnight and noisier round trips are missed.",
          "Self-matched fills do not occur in this data; coordinated activity appears only as round trips, rings and links.",
        ]}
      />
      }
    />
  );
}

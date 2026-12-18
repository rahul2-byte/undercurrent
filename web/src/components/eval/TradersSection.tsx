import { DotIntervalChart, Figure, GroupedColumns, type Tone } from "./charts";
import { fci, fdate, fint, fpct, fsigned, fx, list, num, pair, str } from "./evalutil";
import { Limits, ResultTable, Section } from "./Section";
import type { Json } from "./useEvalData";
import type { ApiState } from "../../useApi";

const RANKINGS: { key: string; label: string; tone: Tone }[] = [
  { key: "shrunk", label: "Shrunk edge (ours)", tone: "ours" },
  { key: "raw", label: "Raw mean markout", tone: "dim" },
  { key: "t", label: "Cluster-robust t", tone: "dim" },
  { key: "hit", label: "Hit rate", tone: "dim" },
  { key: "volume", label: "Total volume", tone: "base" },
  { key: "roi", label: "Hold-to-resolution ROI", tone: "base" },
  { key: "random", label: "Random", tone: "base" },
];

const PERIODS = [
  { key: "p1", label: "Recent 2026, part 1" },
  { key: "p2", label: "Recent 2026, part 2" },
  { key: "election_2024", label: "Election 2024" },
];

export default function TradersSection({ state }: { state: ApiState<Json> }) {
  const d = state.data;
  const P = "persistence.primary_broad";
  const rk = (k: string, f: string) => `${P}.rankings.${k}.${f}`;

  const rows = RANKINGS.map((r) => [
    r.label,
    fsigned(num(d, rk(r.key, "top_decile_mean"))),
    fsigned(num(d, rk(r.key, "top_decile_minus_rest"))) + fci(pair(d, rk(r.key, "ci95.top_decile_minus_rest")), (x) => fx(x)),
    fsigned(num(d, rk(r.key, "top100_mean"))),
    fx(num(d, rk(r.key, "spearman")), 3),
  ]);

  const deciles = list(d, rk("shrunk", "deciles"));
  const decCats = deciles.map((e) => String(num(e, "decile") ?? "n/a"));
  const decVals = deciles.map((e) => num(e, "mean_p2_markout"));
  const posVals = deciles.map((e) => num(e, "share_positive"));

  const periodRows = PERIODS.map((p) => [
    p.label,
    fint(num(d, `counts.${p.key}.wallets`)),
    fint(num(d, `counts.${p.key}.tested`)),
    fint(num(d, `counts.${p.key}.q_lt_0.1`)),
    fint(num(d, `counts.${p.key}.p_lt_0.05_uncorrected`)),
    fint(num(d, `counts.${p.key}.expected_false_positives_at_p_0.05`)),
  ]);

  const sig = `${P}.significant_q_lt_0.1`;

  return (
    <Section
      id="traders"
      title="3. Trader scores"
      verdict="Positive: skill persists, but modest"
      tone="good"
      state={state}
      command="score-wallets"
    >
      <p className="eval-text">
        <strong>What we tested.</strong> A markout measures what the price did after an order, in the order's own direction, so
        the market-wide effect that fooled section 2 cancels. We score {fint(num(d, "run.wallet_periods"))} wallet-periods from{" "}
        {fint(num(d, "run.orders"))} orders, test each wallet's edge against luck (cluster-robust t, a sign-flip permutation test
        across markets, Benjamini-Hochberg at 10%), and ask the question that matters: if you rank wallets by the first period only,
        do the top ones still do better in the second period, after a one-day gap?{" "}
        <strong>What we found.</strong> Yes, modestly. The top decile by shrunk edge beats the rest by{" "}
        {fsigned(num(d, rk("shrunk", "top_decile_minus_rest")))} logit units at 6 h in the later period (
        {fint(num(d, `${P}.n_wallets`))} wallets active in both), and{" "}
        {fpct(num(d, `${sig}.share_positive_in_p2`), 0)} of the {fint(num(d, `${sig}.n_significant_in_p1_and_active_in_p2`))} significant wallets stay
        positive, against {fpct(num(d, `${sig}.share_positive_in_p2_all_evaluated`), 0)} of all evaluated wallets. Total volume and
        resolution ROI do not predict it. The honest comparison is less flattering to our score: the hit rate and the t-statistic
        are as good or better on the top-decile gap ({fsigned(num(d, rk("hit", "top_decile_minus_rest")))} for hit rate), so the shrunk edge is the best estimate
        of skill but not a clearly better ranking. Most wallets are indistinguishable from luck, and in the 2024 window almost none are significant.
      </p>
      <ResultTable
        caption={`Traders: rank wallets on part 1, measure the 6 h markout in part 2 (log-odds; the average wallet scores ${fsigned(num(d, `${P}.p2_mean_markout_all_wallets`))}). Generated ${fdate(str(d, "generated_at"))}.`}
        cols={[
          { h: "Ranking from part 1" },
          { h: "Top decile, part 2", num: true },
          { h: "Top minus rest [95% CI]", num: true },
          { h: "Top 100, part 2", num: true },
          { h: "Spearman", num: true },
        ]}
        rows={rows}
      />
      <ResultTable
        caption="How many wallets have an edge distinguishable from luck (tested: at least 30 orders in 20 markets; q is the false-discovery-rate-adjusted p-value)"
        cols={[
          { h: "Period" },
          { h: "Wallets", num: true },
          { h: "Tested", num: true },
          { h: "q < 0.1", num: true },
          { h: "p < 0.05, uncorrected", num: true },
          { h: "Expected by chance at p < 0.05", num: true },
        ]}
        rows={periodRows}
      />
      <div className="eval-figs">
        <Figure caption="Part-2 markout by decile of the part-1 shrunk-edge ranking">
          <GroupedColumns
            title="Out-of-sample markout by decile of the shrunk-edge ranking"
            desc={`Mean 6 h markout in part 2 for ten groups of wallets ranked on part 1. ${decCats.map((c, i) => `decile ${c}: ${fsigned(decVals[i] ?? null)}`).join("; ")}.`}
            categories={decCats}
            series={[{ name: "Mean 6 h markout, part 2", tone: "ours", values: decVals }]}
            xLabel="Decile of part-1 rank (1 = highest shrunk edge)"
            yLabel="Mean 6 h markout (log-odds)"
            fmt={(x) => x.toFixed(1)}
            signed
          />
          <p className="muted eval-note">
            Share of wallets with a positive part-2 markout falls from {fpct(posVals[0] ?? null, 0)} in decile 1 to{" "}
            {fpct(posVals[posVals.length - 1] ?? null, 0)} in decile 10.
          </p>
        </Figure>
        <Figure caption="Top-decile gap by ranking method, with 95% intervals">
          <DotIntervalChart
            title="Top-decile minus rest, by ranking method"
            desc={`Difference in part-2 markout between the top decile and the rest, for seven ways of ranking. ${RANKINGS.map((r) => `${r.label}: ${fsigned(num(d, rk(r.key, "top_decile_minus_rest")))}`).join("; ")}.`}
            rows={RANKINGS.map((r) => ({
              label: r.label,
              value: num(d, rk(r.key, "top_decile_minus_rest")),
              lo: pair(d, rk(r.key, "ci95.top_decile_minus_rest"))?.[0],
              hi: pair(d, rk(r.key, "ci95.top_decile_minus_rest"))?.[1],
              tone: r.tone,
            }))}
            xLabel="Top decile minus rest, part-2 6 h markout (log-odds)"
            fmt={(x) => x.toFixed(2)}
            allowNegative
          />
        </Figure>
      </div>
      <Limits
        doc="docs/methods/traders.md"
        items={[
          "Persistence covers two periods of a few weeks each; it is a statement about this window, not about trading skill in general.",
          "Survivorship: wallets must trade in both periods and have enough orders, which biases toward persistent traders.",
          "Edge is in log-odds, not dollars. The strongest wallets in the first period trade very small sums, often as snipers on near-decided markets.",
          "Wallets of one owner are separate here (no funding links), and only taker orders are scored.",
          "The 2024 window has almost no significant wallets, so skill is regime-dependent or the tests have less power there.",
          "Wash-like wallets are not excluded from the trader scores.",
        ]}
      />
    </Section>
  );
}

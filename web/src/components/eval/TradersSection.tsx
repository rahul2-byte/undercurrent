import { Bars, DotIntervalChart, Figure, type Tone } from "./charts";
import { fci, fdate, fint, fpct, fsigned, fx, num, pair, str } from "./evalutil";
import type { Finding } from "./findings";
import { Limits, ResultTable, Section } from "./Section";
import type { Json } from "./useEvalData";
import type { ApiState } from "../../useApi";

const RANKINGS: { key: string; label: string; tone: Tone }[] = [
  { key: "shrunk", label: "Our edge score", tone: "ours" },
  { key: "raw", label: "Plain average markout", tone: "dim" },
  { key: "t", label: "t-statistic", tone: "dim" },
  { key: "hit", label: "Hit rate (orders with a gain at 6 h)", tone: "base" },
  { key: "volume", label: "Total volume", tone: "base" },
  { key: "roi", label: "Return if held to the end", tone: "base" },
  { key: "random", label: "Random", tone: "base" },
];

const PERIODS = [
  { key: "p1", label: "Recent 2026, part 1" },
  { key: "p2", label: "Recent 2026, part 2" },
  { key: "election_2024", label: "Election 2024" },
];

export default function TradersSection({ state, finding }: { state: ApiState<Json>; finding: Finding }) {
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
      area="3. Traders"
      finding={finding}
      state={state}
      command="score-wallets"
      figures={
        <>
          <Figure caption="A plain hit rate ranks traders at least as well as our score" sub="How far the top tenth stayed ahead of everyone else in the later period, for seven ways of ranking. Lines are 95% intervals.">
            <DotIntervalChart
              title="Top tenth minus the rest, by ranking method"
              desc={`Gap in later-period markout. ${RANKINGS.map((r) => `${r.label}: ${fsigned(num(d, rk(r.key, "top_decile_minus_rest")))}`).join("; ")}.`}
              rows={RANKINGS.map((r) => ({
                label: r.label,
                value: num(d, rk(r.key, "top_decile_minus_rest")),
                lo: pair(d, rk(r.key, "ci95.top_decile_minus_rest"))?.[0],
                hi: pair(d, rk(r.key, "ci95.top_decile_minus_rest"))?.[1],
                tone: r.tone,
              }))}
              xLabel="Lead of the top tenth (log-odds, 6 h markout)"
              fmt={(x) => x.toFixed(2)}
              allowNegative
            />
          </Figure>
          <Figure caption="Most wallets cannot be told apart from luck" sub="Wallets with enough orders to test, per period, and how many pass the luck check (q below 0.1).">
            <Bars
              title="Share of tested wallets that pass the luck check"
              desc={PERIODS.map((p) => `${p.label}: ${fint(num(d, `counts.${p.key}.q_lt_0.1`))} of ${fint(num(d, `counts.${p.key}.tested`))}`).join("; ")}
              rows={PERIODS.map((p) => {
                const pass = num(d, `counts.${p.key}.q_lt_0.1`);
                const all = num(d, `counts.${p.key}.tested`);
                return { label: `${p.label}: ${fint(pass)} of ${fint(all)} wallets`, value: pass === null || !all ? null : pass / all };
              })}
              fmt={(x) => fpct(x, x < 0.001 ? 2 : 1)}
              max={0.05}
            />
          </Figure>
        </>
      }
      detail={
        <>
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
        </>
      }
      limits={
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
      }
    />
  );
}

import { Bars, DotIntervalChart, Figure, SplitBars, type Tone } from "./charts";
import { fci, fdate, fint, fpct, fsigned, fx, num, pair, str } from "./evalutil";
import type { Finding } from "./findings";
import { Limits, ResultTable, Section } from "./Section";
import type { Json } from "./useEvalData";
import { useApi, type ApiState } from "../../useApi";

const RANKINGS: { key: string; label: string; tone: Tone }[] = [
  { key: "shrunk", label: "Our edge score", tone: "ours" },
  { key: "raw", label: "Plain average markout", tone: "dim" },
  { key: "t", label: "t-statistic", tone: "dim" },
  { key: "hit", label: "Hit rate (orders with a gain at 6 h)", tone: "base" },
  { key: "volume", label: "Total volume", tone: "base" },
  { key: "roi", label: "Return if held to the end", tone: "base" },
  { key: "random", label: "Random", tone: "base" },
];

// The clean ranking test of decision 0018: every ranking's lead, split by the price.
const SPLIT = [
  { key: "price_level_only_hit", label: "Ranked by buying price alone" },
  { key: "hit_rate", label: "Ranked by hit rate" },
  { key: "shrunk_edge", label: "Ranked by our edge score" },
  { key: "excess_hit_shrunk", label: "Ranked by hit rate after price" },
  { key: "excess_edge_shrunk", label: "Ranked by edge after price" },
];

const GROUPS: { key: string; label: string; tone: Tone }[] = [
  { key: "both", label: "Passed before and after the price", tone: "ours" },
  { key: "after", label: "Passed after the price", tone: "dim" },
  { key: "only_before", label: "Passed only with the price left in", tone: "wash" },
  { key: "all", label: "All followed wallets", tone: "base" },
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

  // Decision 0018 and its follow-up: how much of the result is the price level.
  const adj = useApi<Json>("/api/eval/traders-adjusted").data;
  const ranking = useApi<Json>("/api/eval/trader-ranking").data;
  const gap = (k: string, part: string) => num(ranking, `unseen.result.rankings.${k}.gap_edge${part}.value`);
  const splitRows = SPLIT.map((r) => ({ label: r.label, base: gap(r.key, "_price"), rest: gap(r.key, "_excess") }));
  const group = (k: string, f: string) => num(adj, `persistence.groups.${k}.${f}`);
  const passed = (period: string, f: string) => num(adj, `periods.${period}.${f}`);
  const byPriceAlone = num(adj, "calibration.p1.placebo_unadjusted.n_q_lt_0.1");
  // How far a group stayed ahead of all followed wallets, in percentage points.
  const lead = (f: string) => {
    const a = group("before", f);
    const b = group("all", f);
    return a === null || b === null ? null : (a - b) * 100;
  };
  const countRows = PERIODS.map((p) => [
    p.label,
    fint(passed(p.key, "before.q_lt_0.1")),
    fint(passed(p.key, "after.q_lt_0.1")),
    fint(passed(p.key, "both")),
    fint(num(adj, `calibration.${p.key}.placebo_unadjusted.n_q_lt_0.1`)),
    fint(num(adj, `calibration.${p.key}.placebo_adjusted.n_q_lt_0.1`)),
    fint(passed(p.key, "after_result_about_zero")),
  ]);

  return (
    <Section
      id="traders"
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
          <Figure caption="Most wallets cannot be told apart from luck" sub="Wallets with enough orders to test, per period, and how many pass the luck check (q below 0.1), with the price left in.">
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
          {ranking && (
            <Figure
              caption="How much of it is just the price they buy at?"
              sub="How far the top tenth of a ranking stayed ahead of the rest later, in log-odds. Grey: what any order at the same buying price got. Blue: what is left."
              note="One test on weeks not used to choose anything: ranked on 1 September to 13 October, measured on 15 October to 18 November 2026. Buying price alone, using no results at all, does about as well as the hit rate."
            >
              <SplitBars
                title="Lead of the top tenth, split into price and the rest"
                desc={splitRows.map((r) => `${r.label}: price ${fsigned(r.base)}, rest ${fsigned(r.rest)}`).join("; ")}
                rows={splitRows}
                keys={["The price alone", "Left after price"]}
                fmt={(x) => fsigned(x)}
              />
            </Figure>
          )}
          {adj && (
            <Figure
              caption="Wallets that passed only because of price stayed ahead less often"
              sub="Share of wallets still better than their buying prices suggest in part 2, by the luck check they passed in part 1. Lines are 95% intervals."
              note="Better than the price suggests is not the same as a gain: a wallet can lose less than others at its prices."
            >
              <DotIntervalChart
                title="Still better than their prices suggest in the later period"
                desc={GROUPS.map((g) => `${g.label}: ${fpct(group(g.key, "positive_after.value"), 0)} of ${fint(group(g.key, "n"))}`).join("; ")}
                rows={GROUPS.map((g) => ({
                  label: `${g.label} (${fint(group(g.key, "n"))})`,
                  value: group(g.key, "positive_after.value"),
                  lo: pair(adj, `persistence.groups.${g.key}.positive_after.ci95`)?.[0],
                  hi: pair(adj, `persistence.groups.${g.key}.positive_after.ci95`)?.[1],
                  tone: g.tone,
                }))}
                xLabel="Share still ahead of their buying prices"
                fmt={(x) => fpct(x, 0)}
                xMax={1}
              />
            </Figure>
          )}
        </>
      }
      detail={
        <>
      <p className="eval-text">
        <strong>What we tested.</strong> A markout measures what the price did after an order, in the order's own direction, so
        the market-wide effect that fooled the order model cancels. We score {fint(num(d, "run.wallet_periods"))} wallet-periods from{" "}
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
        of skill but not a clearly better ranking. Most wallets are indistinguishable from luck, and with the price left in almost none are significant in the 2024 window.
      </p>
      {adj && (
        <>
          <p className="eval-text">
            <strong>Then we took the price out, and the result got weaker.</strong> Some buying prices drift up by themselves, so each order is
            now compared with the average order of the same period at the same buying price. The{" "}
            {fint(group("before", "n"))} followed wallets that passed the luck check with the price left in were{" "}
            {fpct(group("before", "positive_before.value"), 0)} positive later, against {fpct(group("all", "positive_before.value"), 0)} of all
            followed wallets. Measured after price, the same wallets are {fpct(group("before", "positive_after.value"), 0)} positive against{" "}
            {fpct(group("all", "positive_after.value"), 0)}: the lead shrinks from {fint(lead("positive_before.value"))} points to{" "}
            {fint(lead("positive_after.value"))}. Of the {fint(passed("p1", "before.q_lt_0.1"))} that
            passed in part 1, {fint(passed("p1", "both"))} still pass once the price is out. Made-up wallets with the same markets and prices but
            randomly drawn results pass the old check about {fint(byPriceAlone)} times, so a large part of the old count was price.
          </p>
          <p className="eval-text">
            <strong>Why the count after price can go up.</strong> {fint(passed("p1", "after.q_lt_0.1"))} wallets pass the check after price alone.
            Many did not pass before: they sit near zero themselves while the average order at their prices lost. A large share of orders see no price
            change at all, and the test then reads "nothing happened" as doing better than average. In the 2024 window{" "}
            {fint(passed("election_2024", "after_result_about_zero"))} of {fint(passed("election_2024", "after.q_lt_0.1"))} passers moved by almost
            nothing, and made-up wallets pass about {fint(num(adj, "calibration.election_2024.placebo_adjusted.n_q_lt_0.1"))} times. So we count only
            wallets that pass both checks.
          </p>
          <ResultTable
            caption="Luck check before and after the price is taken out (q below 0.1, same 10% false-discovery rate). Made-up wallets have no skill: whatever they pass is what the check gives away."
            cols={[
              { h: "Period" },
              { h: "Passed before", num: true },
              { h: "Passed after", num: true },
              { h: "Passed both", num: true },
              { h: "Made-up wallets, before", num: true },
              { h: "Made-up wallets, after", num: true },
              { h: "Passed after with no move of their own", num: true },
            ]}
            rows={countRows}
          />
        </>
      )}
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
          "After price compares only buying price and side. Other differences between markets, such as how quickly they move, stay in what is left.",
          "A change in log-odds is not profit: a wallet can be positive here and still lose money.",
          "After the price is taken out, the luck check is too generous in places: made-up wallets that buy above 70¢ pass it about twice as often as they should, and in the 2024 window so do many others.",
        ]}
      />
      }
    />
  );
}

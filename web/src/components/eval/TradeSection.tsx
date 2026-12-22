import { DotIntervalChart, Figure, ReliabilityChart, type RelBin, type Tone } from "./charts";
import { fdate, fint, fmult, fpct, fx, list, num, str } from "./evalutil";
import type { Finding } from "./findings";
import { Limits, ResultTable, Section } from "./Section";
import type { Json } from "./useEvalData";
import type { ApiState } from "../../useApi";

const MODELS: { key: string; label: string }[] = [
  { key: "base_rate", label: "Chance (base rate)" },
  { key: "big_trade_rule", label: "Simple rule: big orders first" },
  { key: "model_a", label: "Unusual score (Model A, Isolation Forest)" },
  { key: "model_b", label: "Pre-move score (Model B, boosted trees)" },
  { key: "market_state_only", label: "Market activity only (Model B without order or wallet)" },
];

// Model inputs in plain words. Blue marks describe the market, grey ones the order or the wallet.
const FEATURES: Record<string, [label: string, market: boolean]> = {
  log_orders_1h: ["Orders in the last hour", true],
  side_price_logit: ["Price paid", true],
  log_vol_24h: ["Volume in the last 24 h", true],
  vol_1h: ["Price wobble in the last hour", true],
  abs_chg_1h: ["Price change in the last hour", true],
  log_usd: ["Size of the order", false],
  wallet_mkt_share: ["Wallet's focus on this market", false],
  log_prior_markets: ["Markets the wallet traded before", false],
  size_rel: ["Size against typical orders", false],
};
const featureLabel = (k: string | null) => {
  const f = k ? FEATURES[k] : undefined;
  return { label: f?.[0] ?? k ?? "n/a", tone: (f?.[1] ? "ours" : "base") as Tone };
};

export default function TradeSection({ state, finding }: { state: ApiState<Json>; finding: Finding }) {
  const d = state.data;
  const m = (k: string, f: string) => `test.metrics.${k}.${f}`;

  const table: string[][] = MODELS.map((mo) => {
    const isBase = mo.key === "base_rate";
    const v = (f: string) => num(d, m(mo.key, `${f}.value`));
    const lo = (f: string) => num(d, m(mo.key, `${f}.ci_low`));
    const hi = (f: string) => num(d, m(mo.key, `${f}.ci_high`));
    const withCi = (f: string, dig: number) => {
      const a = lo(f);
      const b = hi(f);
      return fx(v(f), dig) + (a !== null && b !== null ? ` (${fx(a, dig)} to ${fx(b, dig)})` : "");
    };
    return [
      mo.label,
      withCi("pr_auc", 4),
      withCi("roc_auc", 2),
      withCi("p_at_1000", 3),
      isBase ? "1.0" : fmult(v("lift_pr_auc")),
      isBase ? "n/a" : fx(num(d, `test.within_market_auc.${mo.key}.mean`), 2),
    ];
  });

  const bins: RelBin[] = list(d, "test.calibration.platt.bins")
    .map((b) => ({
      pred: num(b, "mean_pred") ?? NaN,
      obs: num(b, "observed") ?? NaN,
      n: num(b, "n") ?? 0,
    }))
    .filter((b) => Number.isFinite(b.pred) && Number.isFinite(b.obs) && b.obs > 0);

  const imp = list(d, "test.permutation_importance").slice(0, 6).map((e) => ({
    ...featureLabel(str(e, "feature")),
    value: num(e, "pr_auc_drop"),
  }));

  return (
    <Section
      id="trade-anomaly"
      finding={finding}
      state={state}
      command="score-trades"
      figures={
        <>
          <Figure caption="The model relies on how busy the market is" sub="How much worse the full model gets when one input is scrambled. Blue: about the market. Grey: about the order or the wallet.">
            <DotIntervalChart
              title="Which inputs the full model relies on"
              desc={`Drop in PR-AUC when an input is shuffled. ${imp.map((i) => `${i.label}: ${fx(i.value, 4)}`).join("; ")}.`}
              rows={imp}
              xLabel="Drop in PR-AUC when the input is scrambled"
              fmt={(x) => x.toFixed(3)}
            />
          </Figure>
          <Figure caption="Its probabilities can be taken at face value" sub="Each dot is a group of orders; a bigger dot holds more. On the dashed line, what was predicted is what happened.">
            <ReliabilityChart
              title="Predicted against observed rate"
              desc={`${bins.length} groups of orders by predicted probability; dots near the diagonal mean the predictions are well calibrated.`}
              bins={bins}
            />
          </Figure>
        </>
      }
      detail={
        <>
      <p className="eval-text">
        <strong>The first test.</strong> The numbers below, and the two figures above, are about the first version, which the site's order list still uses. The rebuilt model
        is compared with it under <a href="#unseen">Untouched weeks</a>. Two scores for every taker order ({fint(num(d, "data.orders"))} of them): how unusual it is
        (Model A, an Isolation Forest, no labels) and how much it looks like flow that comes before an information move (Model B,
        boosted trees, trained on a weak label from our own move detector). Everything is judged on a later period (
        {str(d, "test.time_range.0") ?? "n/a"} onwards, {fint(num(d, "test.markets"))} markets, {fint(num(d, "test.positives"))} positive orders,
        base rate {fpct(num(d, "test.base_rate"), 2)}) with a six-hour gap between train and test, against a base rate and a big-trade rule.{" "}
        <strong>What we found.</strong> Model B ranks orders {fmult(num(d, m("model_b", "lift_pr_auc.value")))} better than chance in
        PR-AUC, and calibrates well. But a model that sees only the market's recent activity, with no property of the order or wallet, does as
        well ({fmult(num(d, m("market_state_only", "lift_pr_auc.value")))}). The signal is that this market is about to move, not that this
        order is informative. Model A is worse than chance at predicting moves (ROC-AUC {fx(num(d, m("model_a", "roc_auc.value")))}): the most
        unusual orders are huge one-offs in quiet markets, which are less likely than average to precede a move. Unusual is a useful
        description, not a predictor. This negative result is what motivated the markout approach in the Traders section.
      </p>
      <ResultTable
        caption={`Trade anomaly: test period only; 95% intervals resample markets (generated ${fdate(str(d, "generated_at"))}).`}
        cols={[
          { h: "Model" },
          { h: "PR-AUC", num: true },
          { h: "ROC-AUC", num: true },
          { h: "Precision at top 1,000", num: true },
          { h: "PR-AUC lift", num: true },
          { h: "Within-market ROC-AUC", num: true },
        ]}
        rows={table}
      />
      <p className="muted eval-note">
        Calibration (Platt scaling fitted on validation): expected calibration error {fx(num(d, "test.calibration.platt.ece"), 4)}, Brier{" "}
        {fx(num(d, "test.calibration.platt.brier"), 5)} against {fx(num(d, "test.calibration.platt.brier_base_rate_only"), 5)} for always predicting the base rate.
        The binary big-trade rule flags {fint(num(d, "test.big_trade_rule_at_threshold.n_flagged"))} orders with precision{" "}
        {fpct(num(d, "test.big_trade_rule_at_threshold.precision"))}, below the base rate.
      </p>
        </>
      }
      limits={
      <Limits
        doc="docs/methods/trade-anomaly.md"
        items={[
          "The label is weak: moves are themselves model outputs, many have public causes, and a positive order is not evidence of anything.",
          "No order-level lift over the market-state ablation, in the first model or the rebuilt one: both are market-activity detectors.",
          "The first model was tested on one window of a few weeks that has since been looked at many times; the untouched weeks are the cleaner test.",
          "Wallet age is truncated by the data windows: a wallet active before a window opened looks new.",
          "Model A rewards large orders in thin markets and was never validated as a measure of what is interesting.",
          "Calibration drifts at high scores because the base rate rose between validation and test.",
        ]}
      />
      }
    />
  );
}

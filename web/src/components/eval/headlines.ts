// The headline findings, built from live evaluation data. Shared by the Evaluation page and the
// Overview panel so the two can never disagree. A missing field prints "n/a".

import type { EvalData, Json } from "./useEvalData";
import { fci, fint, fmult, fpct, fpp, frate, fsigned, fx, num, pair } from "./evalutil";

export interface Headline {
  id: string;
  /** short label of the model the finding belongs to */
  area: string;
  text: string;
  /** what the finding means for a reader who only reads this line */
  verdict: string;
  anchor: string;
}

const ratio = (a: number | null, b: number | null): number | null => (a === null || b === null || b === 0 ? null : a / b);

export function headlines(d: EvalData): Headline[] {
  const m: Json | null = d.moves.data;
  const t: Json | null = d.trade.data;
  const r: Json | null = d.traders.data;
  const w: Json | null = d.wash.data;

  const nullInfo = ratio(num(m, "alarm_rates.null.ours_by_kind.information"), num(m, "alarm_rates.null.market_days"));
  const out: Headline[] = [];

  out.push({
    id: "moves-alarms",
    area: "Moves",
    text: `Move detector: ${frate(nullInfo)} vs ${frate(num(m, "alarm_rates.null.baseline_per_market_day"))} false alarms per market-day against a fixed 10-point rule; overall recall of injected jumps ${fpct(num(m, "injection.recall_overall.ours.recall"))} vs ${fpct(num(m, "injection.recall_overall.baseline.recall"))}`,
    verdict: "Fewer false alarms, not more detections",
    anchor: "moves",
  });
  out.push({
    id: "moves-direction",
    area: "Moves",
    text: `${fpct(num(m, "resolution_direction.ours_information.observed"))} of detected information moves point toward the market's eventual winner, ${fpp(num(m, "resolution_direction.ours_information.placebo.excess_over_placebo"))} above random windows; ${fpp(num(m, "resolution_direction.ours_information_24h_before_end.placebo.excess_over_placebo"))} when restricted to moves ending over 24 h before the market's last trade`,
    verdict: "A sanity check passed, not proof of information",
    anchor: "moves",
  });
  out.push({
    id: "trade-lift",
    area: "Trade anomaly",
    text: `Pre-move classifier: ${fmult(num(t, "test.metrics.model_b.lift_pr_auc.value"))} PR-AUC lift on the test period, but a market-state-only model matches it (${fmult(num(t, "test.metrics.market_state_only.lift_pr_auc.value"))}); the unsupervised "unusual order" score scores below the base rate (ROC-AUC ${fx(num(t, "test.metrics.model_a.roc_auc.value"))})`,
    verdict: "Predicts that a market will move, not which order is informed",
    anchor: "trade-anomaly",
  });
  out.push({
    id: "traders-persist",
    area: "Traders",
    text: `Trader skill persists out of sample: top-decile gap ${fsigned(num(r, "persistence.primary_broad.rankings.shrunk.top_decile_minus_rest"))} log-odds with the shrunk-edge ranking; hit rate ranks about as well (${fsigned(num(r, "persistence.primary_broad.rankings.hit.top_decile_minus_rest"))}); volume and resolution ROI do not`,
    verdict: "A real, small signal in markouts; the fancier score is not a better ranking",
    anchor: "traders",
  });
  out.push({
    id: "wash-share",
    area: "Wash trading",
    text: `${fpct(num(w, "real_data.by_group.all.wash_share"), 2)} of reported volume is wash-like; ${fpct(num(w, "real_data.wash_share_by_window.election_2024"))} in the 2024 election window vs ${fpct(num(w, "real_data.wash_share_by_window.recent_2026"), 2)} in late 2026`,
    verdict: "Wash-like by a conservative rule, concentrated in a few long-dated markets",
    anchor: "wash",
  });
  out.push({
    id: "wash-honest",
    area: "Wash trading",
    text: `Wash detector: ${fpct(num(w, "injection.recall.ring.rate"), 0)} of injected rings and ${fpct(num(w, "injection.recall.pair_round_trip.rate"), 0)} of injected pair round trips found, but ${fpct(num(w, "injection.decoys_false_positive.decoy_mm_pair_inventory.rate"))} of market-maker look-alikes are flagged too, and precision on real data is unmeasured`,
    verdict: "Recall on our own patterns only; the false-positive rate is the weak spot",
    anchor: "wash",
  });
  return out;
}

// Small helpers re-exported for sections that need the same formatting as the headlines.
export { fci, fint, pair };

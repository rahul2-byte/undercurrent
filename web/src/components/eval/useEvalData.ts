import type { ApiState } from "../../useApi";
import { useApi } from "../../useApi";

// The evaluation JSONs are large and loosely typed on purpose: every read goes through the
// safe helpers in evalutil.ts, so a missing field is "n/a" and never a crash.
export type Json = Record<string, unknown>;

export interface EvalData {
  moves: ApiState<Json>;
  trade: ApiState<Json>;
  traders: ApiState<Json>;
  wash: ApiState<Json>;
  /** From the move explainer; a 404 until it has been run, and the page shows "pending". */
  explainer: ApiState<Json>;
  /** The locked recipes on six weeks nobody had looked at (decision 0016). */
  unseen: ApiState<Json>;
  /** What the move forecast knows beyond the timetable. */
  coming: ApiState<Json>;
  /** Trader scores with the price level taken out (decision 0018). */
  adjusted: ApiState<Json>;
  /** The source's clock against the chain's (decision 0020). */
  clock: ApiState<Json>;
  /** The live forecast on later orders, and the whole board on replayed days (decision 0021). */
  predictions: ApiState<Json>;
  record: ApiState<Json>;
}

export function useEvalData(): EvalData {
  return {
    moves: useApi<Json>("/api/eval/moves"),
    trade: useApi<Json>("/api/eval/trade-anomaly"),
    traders: useApi<Json>("/api/eval/traders"),
    wash: useApi<Json>("/api/eval/wash"),
    explainer: useApi<Json>("/api/eval/explainer"),
    unseen: useApi<Json>("/api/eval/unseen"),
    coming: useApi<Json>("/api/eval/move-coming"),
    adjusted: useApi<Json>("/api/eval/traders-adjusted"),
    clock: useApi<Json>("/api/eval/block-times"),
    predictions: useApi<Json>("/api/eval/live-forecast"),
    record: useApi<Json>("/api/eval/live-record"),
  };
}

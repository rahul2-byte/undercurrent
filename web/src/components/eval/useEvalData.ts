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
  /** HUB-47 adds /api/eval/explainer; until then this is a 404 and the page shows "pending". */
  explainer: ApiState<Json>;
}

export function useEvalData(): EvalData {
  return {
    moves: useApi<Json>("/api/eval/moves"),
    trade: useApi<Json>("/api/eval/trade-anomaly"),
    traders: useApi<Json>("/api/eval/traders"),
    wash: useApi<Json>("/api/eval/wash"),
    explainer: useApi<Json>("/api/eval/explainer"),
  };
}

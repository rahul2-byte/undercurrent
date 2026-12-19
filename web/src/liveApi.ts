// Types mirror src/undercurrent/api/live.py. Times are unix seconds (UTC); prices are 0-1.

export interface LiveRun {
  name: string;
  source: "live" | "replay";
  engine: LiveEngineState;
  last_ts: number | null;
  alerts: number;
}

export type LiveEngineState = "running" | "warming" | "stalled" | "stopped";

export interface LiveStatus {
  run: string | null;
  exists: boolean;
  now: number;
  source: "live" | "replay" | null;
  engine: LiveEngineState;
  phase: string | null;
  mode: "quick" | "catch_up" | null;
  start_ts: number | null;
  last_ts: number | null;
  last_block: number | null;
  head_block: number | null;
  behind_s: number | null;
  fills: number;
  fills_per_minute: number | null;
  blocks_per_s: number | null;
  eta_s: number | null;
  progress: number | null;
  limited_history_until: number | null;
  data_end_ts: number | null;
  late_gaps: number;
  unaudited: number;
  unaudited_blocks: number;
  node_errors: number;
  starts: number;
  speed: number | null;
  error: string | null;
  counts: Partial<Record<LiveType, number>>;
  move_kinds: Partial<Record<string, number>>;
  withdrawn: number;
}

export type LiveType = "move" | "order" | "wash";

export interface LiveAlert {
  id: string;
  type: LiveType;
  market_id: string;
  question: string | null;
  created_ts: number;
  event_ts: number;
  updated_ts: number;
  status: "open" | "final" | "withdrawn";
  severity: number;
  kind: "pending" | "information" | "reverted" | "resolution" | "pair" | "ring" | null;
  direction: "up" | "down" | null;
  usd: number | null;
  delta_pp: number | null;
  p_before: number | null;
  p_end: number | null;
  yes_price: number | null;
  n_wallets: number | null;
  reason: string | null;
  delay_s: number;
  restarted: boolean;
  unnamed: boolean;
  withdrawn_reason: string | null;
  limited_history: boolean;
  caught_up: boolean;
  market_known: boolean;
}

export interface LiveAlertPage {
  run: string | null;
  items: LiveAlert[];
  next_cursor: string | null;
  updated_through: number | null;
}

export interface TraderScore {
  period: string;
  data_through: number;
  n_orders: number | null;
  edge_6h: number | null;
  q_value: number | null;
  anom_pct: number | null;
}

// The engine's payload, as much of it as the page reads; fields differ by alert type.
export interface LivePayload {
  note?: string;
  history?: [number, string][];
  detected_ts?: number;
  at_creation?: { start_ts: number; end_ts: number; delta_pp: number; p_before: number; p_end: number };
  start_since_ts?: number;
  start_ts?: number;
  end_ts?: number;
  p_1h?: number;
  p_6h?: number;
  retained?: number;
  z?: number;
  n_trades?: number;
  reasons?: string[];
  unusual_score?: number;
  threshold?: number;
  pre_move_model_prob?: number;
  n_fills?: number;
  trader_score?: TraderScore | null;
  trader_scores?: Record<string, TraderScore>;
  n_matches?: number;
  median_lag_s?: number;
  market_wash_usd_day?: number;
  market_usd_day?: number;
}

export interface LiveAlertDetail {
  alert: LiveAlert;
  payload: LivePayload;
  wallets: { address: string; known: boolean }[];
}

export interface LiveSeries {
  series: { t: number; p: number; usd_volume: number; n_trades: number }[];
  start_ts: number;
  end_ts: number;
  complete_through: number | null;
}

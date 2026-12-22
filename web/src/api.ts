// Types mirror src/undercurrent/api/schemas.py. Times are unix seconds (UTC); prices are 0-1.

export interface MarketSummary {
  id: string;
  question: string;
  event_title: string | null;
  event_slug: string | null;
  closed: boolean;
  winner: string | null;
  is_focus: boolean;
  window: string | null;
  n_trades: number;
  usd_volume: number;
  n_unique_wallets: number;
  last_yes_price: number | null;
  first_ts: number;
  last_ts: number;
}

export interface MarketDetail extends MarketSummary {
  slug: string | null;
  condition_id: string | null;
  answer1: string | null;
  answer2: string | null;
  neg_risk: boolean;
  created_at: string | null;
  end_date: string | null;
}

export interface MarketPage {
  total: number;
  limit: number;
  offset: number;
  items: MarketSummary[];
}

export interface WindowStat {
  window: string;
  n_trades: number;
  usd_volume: number;
  n_markets: number;
  focus_trades: number;
  focus_usd_volume: number;
  focus_markets: number;
  first_ts: number;
  last_ts: number;
}

export interface Overview {
  n_trades: number;
  usd_volume: number;
  n_markets: number;
  n_focus_markets: number;
  n_wallets: number;
  first_ts: number;
  last_ts: number;
  windows: WindowStat[];
  top_markets: MarketSummary[];
}

export interface Bar {
  t: number;
  open: number;
  high: number;
  low: number;
  close: number;
  vwap: number | null;
  usd_volume: number;
  n_trades: number;
}

export interface BarsResponse {
  market_id: string;
  interval: "5m" | "1h";
  bars: Bar[];
}

export interface Trade {
  timestamp: number;
  block_number: number;
  log_index: number;
  transaction_hash: string;
  maker: string;
  taker: string;
  taker_direction: "BUY" | "SELL";
  side: "YES" | "NO";
  price: number;
  yes_price: number;
  usd_amount: number;
}

export interface TradesResponse {
  market_id: string;
  trades: Trade[];
  next_cursor: string | null;
}

// --- price moves; mirrors the Move* models in api/schemas.py ---------------------

export type MoveKind = "information" | "reverted" | "resolution";

export interface Move {
  move_id: string;
  market_id: string;
  window: string;
  direction: "up" | "down";
  kind: MoveKind;
  start_ts: number;
  start_block: number;
  start_log_index: number;
  end_ts: number;
  p_before: number;
  p_end: number;
  delta_pp: number;
  delta_logit: number;
  z: number;
  horizon_min: number;
  usd_volume: number;
  n_trades: number;
  n_wallets: number;
  p_1h: number;
  p_6h: number;
  p_6h_observed: boolean;
  retained: number;
  start_method: string;
}

export interface MoveRow extends Move {
  question: string;
  event_title: string | null;
}

export interface MovePage {
  total: number;
  limit: number;
  offset: number;
  items: MoveRow[];
}

export interface MarketMoves {
  market_id: string;
  moves: Move[];
}

export interface WalletShare {
  wallet: string;
  usd_volume: number;
  share: number;
  n_trades: number;
  net_yes_tokens: number;
}

export interface MinutePoint {
  t: number;
  p: number;
  usd_volume: number;
  n_trades: number;
}

export interface MoveDetail {
  move: Move;
  market: MarketDetail;
  total_usd: number;
  top_wallets: WalletShare[];
  first_trades: Trade[];
  series: MinutePoint[];
  pre_move_orders: PreMoveOrder[];
}

// --- trade anomaly model; mirrors the Unusual* models in api/schemas.py ----------------

export interface UnusualOrder {
  market_id: string;
  window: string;
  ts: number;
  block_number: number;
  log_index: number;
  taker: string;
  direction: 1 | -1; // on the YES scale: +1 pushes the YES price up
  usd: number;
  price: number;
  n_fills: number;
  label: 0 | 1 | null;
  split: "train" | "embargo" | "val" | "test";
  score_a: number; // percentile (0-1) of the Isolation Forest anomaly score
  prob_b: number; // calibrated probability that a same-direction information move follows within 6 h
  prob_first?: number | null; // the first model's value, where prob_b is the rebuilt model's
  reasons: string[];
}

export interface UnusualOrderRow extends UnusualOrder {
  question: string | null;
  event_title: string | null;
}

export interface UnusualPage {
  total: number;
  limit: number;
  offset: number;
  model: "a" | "b";
  premove_model?: "first" | "rebuilt"; // rebuilt: only orders later than its training data
  from_ts?: number | null;
  items: UnusualOrderRow[];
}

// Both pre-move models on every order after the rebuilt one's training data.
export interface PremoveEval {
  orders: number;
  base_rate: number;
  scores: Record<"v2" | "original", { pr_auc: number; precision_top_1pct: number; pr_auc_ci95: [number, number] }>;
}

export interface MarketUnusual {
  market_id: string;
  model: "a" | "b";
  orders: UnusualOrder[];
}

export interface PreMoveOrder extends UnusualOrder {
  minutes_before: number;
}

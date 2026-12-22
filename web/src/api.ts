// Response types of the API, one section per backend module in src/undercurrent/api/. They are kept
// in one file so that a change in the backend has one place to land. Times are unix seconds (UTC);
// prices are 0-1.

// --- markets, price moves and unusual orders (schemas.py) ----------------------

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

interface WindowStat {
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

interface WalletShare {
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

// --- the move explainer (explain.py) -------------------------------------------

export interface TimelineEvent {
  ts: number;
  kind: "order" | "move_start" | "news" | "move_end" | "persist";
  id: string;
  label: string;
  unusual: boolean;
  uncertainty_s: number; // 0 for trades; 900 for GDELT "seen" times
  block: number | null;
  log_index: number | null;
  url: string | null;
  domain: string | null;
  match: string | null;
  background: boolean;
}

interface Headline {
  claim: boolean; // true only when trading clearly came before the first news seen
  text: string;
}

interface NewsItem {
  id: string;
  url: string;
  title: string;
  domain: string;
  seen_ts: number;
  lead_s: number;
  score: number;
  match: string;
}

interface NewsBlock {
  coverage: string;
  query: string | null;
  source: "gkg_raw" | "doc_api" | null;
  files_present: number | null;
  files_expected: number | null;
  n_articles: number | null;
  truncated: boolean;
  n_relevant_in_frame: number;
  items: NewsItem[];
}

interface TimelineClaim {
  ts: number;
  claim: string;
  evidence_ids: string[];
}

export interface Explanation {
  driver: "news" | "flow" | "unclear";
  confidence: string;
  summary: string;
  timeline: TimelineClaim[];
  caveats: string[];
  rule: string | null;
  strength: string | null;
  facts: Record<string, unknown> | null;
  grounding: { ok?: boolean; flags?: string[]; citation_validity?: number | null } | null;
}

export interface MoveExplanation {
  move_id: string;
  headline: Headline;
  timeline: TimelineEvent[];
  news: NewsBlock;
  rule_explanation: Explanation;
}

// --- traders (wallets.py) ------------------------------------------------------

export interface WalletRow {
  wallet: string;
  period: string;
  n_orders: number;
  n_markets: number;
  usd: number;
  edge: number | null;
  edge_lo: number | null;
  edge_hi: number | null;
  mean_markout: number | null;
  t_stat: number | null;
  p_value: number | null;
  q_value: number | null;
  tested: boolean;
  anomaly_pct: number | null;
  reasons: string[];
  // The same wallet with the price level taken out; null when that has not been computed.
  edge_adj: number | null;
  edge_adj_lo: number | null;
  edge_adj_hi: number | null;
  mean_markout_adj: number | null;
  q_adj: number | null;
  buy_price: number | null;
}

export interface WalletPage {
  total: number;
  limit: number;
  offset: number;
  period: string;
  sort: string;
  adjusted_available: boolean;
  items: WalletRow[];
}

export interface PeriodStats extends WalletRow {
  label: string;
  hit_rate: number | null;
  roi_res: number | null;
  n_roi: number;
  hhi: number | null;
  top_share: number | null;
  pre_move_share: number | null;
  maker_share: number | null;
  age_days: number | null;
  first_order_usd: number | null;
  fresh_big_first: boolean;
  edge_1h: number | null;
  edge_24h: number | null;
  verdict: string;
  hit_adj: number | null;
  hit_price: number | null;
  price_part: number | null;
}

interface WalletMarket {
  market_id: string;
  question: string | null;
  window: string;
  n_orders: number;
  usd: number;
  mean_markout_6h: number | null;
}

interface WalletOrder {
  market_id: string;
  question: string | null;
  ts: number;
  block_number: number;
  log_index: number;
  direction: number;
  price: number;
  usd: number;
  markout_5m: number | null;
  markout_1h: number | null;
  markout_6h: number | null;
  markout_24h: number | null;
  resolution_return: number | null;
  label: number | null;
  reasons: string[];
}

export interface WalletProfile {
  wallet: string;
  periods: PeriodStats[];
  markets: WalletMarket[];
  orders: WalletOrder[];
  series: { time: number; value: number }[];
  series_note: string;
  wash: {
    available: boolean;
    wash_usd: number | null;
    wash_share: number | null;
    cluster_id: string | null;
    linked_group_id: string | null;
  };
}

// --- wash-like volume (wash.py) ------------------------------------------------

export interface WashMarketRow {
  market_id: string;
  question: string | null;
  window: string | null;
  is_focus: boolean;
  reported_usd: number;
  self_usd: number;
  round_trip_usd: number;
  ring_usd: number;
  wash_usd: number;
  wash_share: number;
  adjusted_usd: number;
  n_fills: number;
}

interface WashTotals {
  markets: number;
  reported_usd: number;
  wash_usd: number;
  wash_share: number;
}

export interface WashMarketPage {
  total: number;
  limit: number;
  offset: number;
  available: boolean;
  totals: WashTotals;
  items: WashMarketRow[];
}

interface ClusterRow {
  id: string;
  kind: "cluster" | "linked";
  n_wallets: number;
  n_markets: number;
  volume: number | null;
  cancellation: number | null;
  score: number | null;
  n_pairs: number | null;
  n_rings: number | null;
  wallets: string[];
}

export interface ClusterPage {
  total: number;
  limit: number;
  offset: number;
  items: ClusterRow[];
}

interface Member {
  wallet: string;
  volume: number;
  net_tokens: number;
  gross_tokens: number;
  net_share: number | null;
  n_markets: number;
  wash_share: number | null;
}

export interface Edge {
  wallet_a: string;
  wallet_b: string;
  usd: number;
  n_markets: number;
  lift: number | null;
}

interface ClusterMarket {
  market_id: string;
  question: string | null;
  usd: number;
  kind: string;
}

export interface ClusterDetail {
  id: string;
  kind: "cluster" | "linked";
  n_wallets: number;
  n_markets: number;
  volume: number | null;
  cancellation: number | null;
  score: number | null;
  reasons: string[];
  members: Member[];
  edges: Edge[];
  edges_total: number;
  markets: ClusterMarket[];
}

interface PairRow {
  wallet_a: string;
  wallet_b: string;
  matched_usd: number;
  n_matches: number;
  median_lag_s: number;
  cancellation: number;
  share: number;
  gross_usd: number;
  n_fills: number;
}

export interface MarketWash {
  market_id: string;
  available: boolean;
  reported_usd: number | null;
  self_usd: number | null;
  round_trip_usd: number | null;
  ring_usd: number | null;
  round_trip_24h_usd: number | null;
  wash_usd: number | null;
  wash_share: number | null;
  adjusted_usd: number | null;
  top_pairs: PairRow[];
  cluster_ids: string[];
}

export interface Rate {
  n: number;
  found: number;
  rate: number | null;
  ci95: [number, number];
}

// The parts of derived/eval/wash_eval.json the Wash page shows.
export interface WashEval {
  generated_at_ist: string;
  real_data: {
    by_group: Record<string, { markets: number; reported_usd: number; wash_usd: number; wash_share: number;
      self_usd: number; round_trip_usd: number; ring_usd: number }>;
    wash_share_by_window?: Record<string, number>;
  };
  injection: {
    n_patterns: number;
    recall: Record<string, Rate>;
    decoys_false_positive: Record<string, Rate>;
  };
  link_null: {
    real_significant: number | null;
    permutation_null: { significant_per_replicate: number[] };
    circular_shift_null: { significant_per_replicate: number[]; candidates_per_replicate: number[] };
  };
}

// --- the live board (threads.py) -----------------------------------------------

type ThreadType = "forecast" | "order" | "surprise";
type ThreadStatus = "open" | "true" | "false" | "void" | "missed" | "with" | "against" | "flat";

interface MoveFacts {
  direction: "up" | "down";
  delta_pp: number;
  start_ts: number;
  p_before: number;
  p_end: number;
  kind: "pending" | "information" | "reverted" | "resolution";
  usd: number;
}

export interface Thread {
  id: string;
  type: ThreadType;
  market_id: string;
  question: string | null;
  opened_ts: number;
  due_ts: number | null;
  closed_ts: number | null;
  status: ThreadStatus;
  p: number | null;
  price: number | null;
  result: Partial<MoveFacts> & { lead_s?: number; price?: number | null; change_pp?: number };
  in_time: boolean;
  posts: number;
  updated_ts: number;
  market_known: boolean;
}

export interface Post {
  seq: number;
  ts: number;
  wall: number;
  kind: "opened" | "update" | "hit" | "settled" | "miss" | "void" | "taken_back" | "surprise" | "seen" | "checked";
  // Fields differ by kind; components/board/words.ts turns them into sentences.
  body: Partial<Omit<MoveFacts, "direction">> & {
    p?: number;
    p_was?: number;
    price?: number | null;
    price_was?: number;
    due_ts?: number;
    lead_s?: number;
    why?: string | [string, number][];
    facts?: { trades_10m: number; trades_usual_10m: number; usd_1h: number; swing_1h: number; swing_24h: number };
    direction?: "up" | "down" | "yes_up" | "yes_down";
    reasons?: string[];
    order_ts?: number;
    outcome?: "with" | "against" | "flat";
    change_pp?: number;
  };
  hash: string;
}

export interface ThreadDetail {
  thread: Thread;
  posts: Post[];
  prices: [number, number][];
}

interface BoardRecord {
  open: number;
  true: number;
  false: number;
  void: number;
  missed: number;
  late: number;
  due_true: number;
  due_false: number;
  precision: number | null;
  control_true: number;
  control_false: number;
  control_rate: number | null;
  recall: number | null;
  lead_median_s: number | null;
  kinds: Partial<Record<MoveFacts["kind"], number>>;
  orders: Partial<Record<ThreadStatus, number>>;
}

export interface PulseMarket {
  market_id: string;
  question: string | null;
  ts: number;
  p: number;
  price: number;
  usd_1h: number;
  moving: boolean;
  has_thread: boolean;
}

export interface Board {
  run: string | null;
  source: "live" | "replay" | null;
  engine: "running" | "warming" | "stalled" | "stopped";
  last_ts: number | null;
  speak_at: number;
  markets_watched: number;
  record: BoardRecord;
  pulse: PulseMarket[];
  posts: number;
  /** "live" once a live run has caught up with the chain */
  phase?: string | null;
  /** seconds behind the clock, live runs only */
  behind_s?: number | null;
}

export interface LiveRun {
  name: string;
  source: "live" | "replay";
}

export interface LogCheck {
  posts: number;
  broken_at: number | null;
  last_hash: string;
}

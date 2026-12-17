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

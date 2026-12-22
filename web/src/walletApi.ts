// Types mirror src/undercurrent/api/wallets.py, plus formatters for the trader pages.
// (Kept out of api.ts / format.ts, which other pieces edit.)
import { fmtTop } from "./format";

export type Period = "recent_2026" | "election_2024" | "p1" | "p2";

export const PERIOD_OPTIONS: { value: Period; label: string }[] = [
  { value: "recent_2026", label: "Recent 2026 (all)" },
  { value: "p1", label: "Recent 2026, part 1 (to 19 Nov)" },
  { value: "p2", label: "Recent 2026, part 2 (from 20 Nov)" },
  { value: "election_2024", label: "Election 2024" },
];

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

export interface WalletMarket {
  market_id: string;
  question: string | null;
  window: string;
  n_orders: number;
  usd: number;
  mean_markout_6h: number | null;
}

export interface WalletOrder {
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

// Markouts and edges are in logit units (log-odds). Shown signed with two decimals.
export const fmtLogit = (x: number | null): string =>
  x === null ? "n/a" : Math.abs(x) < 0.005 ? "0.00" : `${x >= 0 ? "+" : "\u2212"}${Math.abs(x).toFixed(2)}`;

export const fmtCi = (lo: number | null, hi: number | null): string =>
  lo === null || hi === null ? "n/a" : `${fmtLogit(lo)} to ${fmtLogit(hi)}`;

export function fmtQ(q: number | null): string {
  if (q === null) return "not tested";
  return q < 0.001 ? "< 0.001" : q.toFixed(q < 0.1 ? 3 : 2);
}

export const SIGNIFICANT = 0.1;
export const isSignificant = (q: number | null): boolean => q !== null && q < SIGNIFICANT;
export const fmtPercentile = (p: number | null): string => (p === null ? "n/a" : fmtTop(p));
export const fmtShare = (x: number | null): string => (x === null ? "n/a" : `${(x * 100).toFixed(0)}%`);

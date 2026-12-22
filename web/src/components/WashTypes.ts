// Response types of the wash endpoints (they mirror src/undercurrent/api/wash.py).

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

export interface WashTotals {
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

export interface ClusterRow {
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

export interface Member {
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

export interface ClusterMarket {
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

export interface PairRow {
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
  review_set: { rows: number; precision_on_real_data: string };
}

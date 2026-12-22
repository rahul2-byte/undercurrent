// Types mirror src/undercurrent/api/threads.py. Times are unix seconds (UTC); prices are 0-1.

export type ThreadType = "forecast" | "order" | "surprise";
export type ThreadStatus = "open" | "true" | "false" | "void" | "missed" | "with" | "against" | "flat";

export interface MoveFacts {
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

export interface BoardRecord {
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
}

export interface LogCheck {
  posts: number;
  broken_at: number | null;
  last_hash: string;
}

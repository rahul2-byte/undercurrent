// Response types of the explainer endpoints (they mirror src/undercurrent/api/explain.py).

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

export interface Headline {
  claim: boolean; // true only when trading clearly came before the first news seen
  text: string;
}

export interface NewsItem {
  id: string;
  url: string;
  title: string;
  domain: string;
  seen_ts: number;
  lead_s: number;
  score: number;
  match: string;
}

export interface NewsBlock {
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

export interface TimelineClaim {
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

export interface LLMBlock {
  status: string;
  note: string | null;
  model: string | null;
  via: string | null;
  created_at: number | null;
  explanation: Explanation | null;
}

export interface MoveExplanation {
  move_id: string;
  headline: Headline;
  timeline: TimelineEvent[];
  news: NewsBlock;
  rule_explanation: Explanation;
  llm: LLMBlock;
}

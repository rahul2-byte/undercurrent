# Architecture

## The system in one paragraph

Undercurrent turns a public archive of Polymarket trades into five layers that each depend only on the ones before. `scripts/download_data.py` fetches two time windows of the archive as parquet parts; `build-warehouse` loads them into a DuckDB warehouse of facts (trades, markets, 5-minute bars). Four batch jobs read the warehouse and write model outputs, never facts, to `data/derived/`: `detect-moves` (price moves), `score-trades` (order anomaly scores), `score-wallets` (order markouts and trader scores, built on the first two) and `detect-wash` (wash-like volume and linked wallets). Each job also writes an evaluation JSON to `data/derived/eval/` with its numbers against baselines. A thin read-only FastAPI app joins warehouse tables and derived files in SQL and serves JSON, including the evaluation files. A React and TypeScript site shows markets, moves, unusual trades, traders and wash clusters, and a Results page that reads every number from the `/api/eval/*` endpoints at runtime. The move explainer ([methods/explainer.md](methods/explainer.md)) builds an evidence pack per move, adds timestamped GDELT news and a block-exact timeline, and shows a rule-based explanation on the move page; its Claude Haiku layer is built and tested but runs only once API credentials exist, and the news backfill is limited by GDELT's rate limit.

## Results page

`web/src/pages/Evaluation.tsx` (route `/evaluation`) renders one section per model in pipeline order (moves, trade anomaly, trader scores, wash trading, explainer). Components are in `web/src/components/eval/`: `Section.tsx` (section frame, results table and limits behind disclosures), one `*Section.tsx` per model, `charts.tsx` (hand-written accessible SVG charts: dot-and-interval, step lines, signed columns, unit squares, reliability plot), `evalutil.ts` (safe readers: a missing endpoint or field becomes "n/a", never an exception), `findings.tsx` (the five findings, shared with the Overview; a claim falls back to a neutral title if the numbers stop supporting it) and `useEvalData.ts` (the five fetches). Nothing is hard-coded: prose, tables and chart data are built from the JSON at runtime. The explainer section calls `/api/eval/explainer`; if that file is missing, the page shows "pending". `GET /api/eval` (`api/evaluation.py`) lists which evaluation files exist and when they were generated.

## Live layer

`live/engine*.py` runs the detectors on trade batches from a warehouse replay or the Polygon follower and writes `data/live/<run>/` (SQLite in WAL mode, hourly trade parquet, a checkpoint). `live/runner.py` (`undercurrent live`) drives it from the chain; `api/live.py` reads those files (`/api/live/*`, `/api/eval/live|chain|drift`); `web/src/pages/Live.tsx` (route `/live`) polls them. `live/drift.py` and `live/retrain.py` compare recent data with the training period and test a newer pre-move model against the current one, both on `live/feature_sample.py`, which runs the batch feature code. See [methods/live-engine.md](methods/live-engine.md) and [methods/live.md](methods/live.md).

## Data flow

```
Hugging Face dataset                scripts/download_data.py
SII-WANGZJ/Polymarket_data  ──────► data/raw/markets.parquet
(51 GB trades.parquet)              data/raw/trades/part-*.parquet   (row groups in our 2 windows)
                                              │
                          undercurrent build-warehouse   (src/undercurrent/warehouse/build.py)
                                              ▼
                                  data/warehouse.duckdb
                                    trades        VIEW over the parquet parts (+ yes_price, window)
                                    markets       table (+ winner, is_focus)
                                    market_stats  table (trades, volume, wallets, last price)
                                    bars          table (5-minute OHLC + VWAP, focus markets)
                                    window_stats, build_info, market_summary (view)
                                              │
                          undercurrent detect-moves   (src/undercurrent/moves/)
                                              ▼
                                  data/derived/            (model outputs, NOT in the warehouse)
                                    moves.parquet           one row per detected price move
                                    eval/moves_eval.json    detector evaluation vs a baseline
                                    eval/baseline_moves.parquet
                                              │
                          undercurrent score-trades   (src/undercurrent/trades/)
                                              ▼
                                  data/derived/            (the scores layer)
                                    trade_scores.parquet    one row per taker order: score_a, prob_b, label, reasons
                                    eval/trade_anomaly_eval.json   test-split metrics, baselines, case studies
                                    models/trade_models.joblib     Isolation Forest + boosted trees + calibrators
                          undercurrent detect-wash   (src/undercurrent/wash/)
                                    market_wash.parquet     reported vs wash-like USD per market, by detector
                                    wash_pairs / wash_clusters / wash_edges / wallet_links / wallet_wash .parquet
                                    eval/wash_eval.json     injection recall, decoy false positives, null calibration
                                              │
                                              │  read-only warehouse connection; derived files
                                              │  read with read_parquet in the same queries
                                              ▼
                          FastAPI  undercurrent.api.main:app   (:8000, /api/...)
                                              │  JSON (Vite proxies /api)
                                              ▼
                          React + TypeScript + lightweight-charts   (web/, :5173)
```

## Pieces

- `src/undercurrent/config.py`: data paths (`UNDERCURRENT_DATA`) and the two time windows.
- `src/undercurrent/warehouse/build.py`: the whole warehouse build; rebuilds from scratch into a
  temporary file and renames it into place.
- `src/undercurrent/api/`: `db.py` (read-only connection, one cursor per request), `routes.py`
  (one SQL query per endpoint), `schemas.py` (response models), `main.py` (app, CORS).
- `src/undercurrent/moves/`: the price-move detector. `core.py` (pure numpy functions on one market's
  trades), `run.py` (chunked batch job over the warehouse, up to 4 worker processes, memory and disk
  guards), `evaluate.py` (synthetic-jump injection, alarm rates, resolution-direction check).
  Method and results: [methods/moves.md](methods/moves.md).
- `src/undercurrent/api/moves.py`: the move endpoints (`/api/moves`, `/api/markets/{id}/moves`,
  `/api/moves/{id}`, `/api/eval/moves`).
- `src/undercurrent/trades/`: the trade anomaly model. `core.py` (pure numpy: order features, weak
  label, reasons), `stages.py` (worker jobs: wallet history by wallet-hash bucket, market features
  by market chunk, join), `model.py` (Isolation Forest, gradient boosting, calibration), `evaluate.py`
  (metrics and market-bootstrap), `report.py` (writes the evaluation JSON), `run.py` (orchestration,
  guards, up to 4 worker processes). Method and results: [methods/trade-anomaly.md](methods/trade-anomaly.md).
- `src/undercurrent/api/trades.py`: `/api/unusual-trades`, `/api/markets/{id}/unusual-trades`,
  `/api/eval/trade-anomaly`, and the "before the move" orders that `/api/moves/{id}` now returns.
- `src/undercurrent/wallets/`: order markouts and trader scores. Markouts per taker order, wallet
  features per period, cluster-robust t, empirical-Bayes shrunk edge, sign-flip permutation p-values
  with BH-FDR q-values, an Isolation Forest "unusual trader" percentile and the out-of-sample
  persistence evaluation. Method, results and module notes: [methods/traders.md](methods/traders.md).
- `src/undercurrent/api/wallets.py`: `/api/wallets`, `/api/wallets/{address}`, `/api/eval/traders`.
- `src/undercurrent/wash/`: wash-like volume and linked wallets. `core.py` (pure numpy: token flow, self-matched
  fills, FIFO pair round trips, ring peeling, deduplication), `links.py` (co-trading pairs, the shuffle null,
  Benjamini-Hochberg, link-group splitting), `run.py` (chunked batch job over all markets, up to 3 workers,
  aggregation of clusters, links, market and wallet tables), `evaluate.py` (synthetic injection with decoys,
  link-test calibration and recall, real-data summary), `review.py` (the 80-row human review CSV). Method,
  results and architecture notes: [methods/wash.md](methods/wash.md); choices: [decision 0009](decisions/0009-wash-detection-design.md).
- `src/undercurrent/api/wash.py`: `/api/wash/markets`, `/api/wash/clusters`, `/api/wash/clusters/{id}`,
  `/api/markets/{id}/wash`, `/api/eval/wash` (its pydantic schemas live in the same file).
- `src/undercurrent/api/evaluation.py`: `/api/eval`, an index of the evaluation files (available, generated_at).
- `web/src/`: `pages/` (Overview, Guide, Markets, Market, Moves, Move, Unusual, Wash, Wallets, Evaluation), `components/` (tables, charts,
  move badges, the unusual-trades table), `api.ts` (types that mirror `schemas.py`), `format.ts`
  (USD, cents, UTC time).

## Conventions

- Times are unix seconds in UTC everywhere in the API; the website formats them as UTC.
- Prices: raw `price` is the price of the token traded; `yes_price` is the same trade on the
  YES scale (`1 - price` for NO trades). Charts and stats use `yes_price`.
- Focus markets: short-horizon crypto "Up or Down" markets are flagged `is_focus = false` and
  left out of lists and bars by default ([decision 0003](decisions/0003-focus-markets.md)).
- 1-hour bars are not stored; they are computed from the 5-minute bars on request.
- Trade paging uses an opaque `cursor` encoding (timestamp, block, log index) of the last row, so
  pages have no gaps or repeats even when many trades share a second.

## Derived layer

The warehouse holds facts. Model outputs live in `data/derived/` as parquet/JSON, one command per
output, so rebuilding the warehouse never wipes them and each can be regenerated alone
([decision 0005](decisions/0005-derived-outputs.md)). The API reads them with `read_parquet` through
its read-only connection and returns empty results when a file does not exist yet. Moves are the first
derived output, trade scores the second (`trade_scores.parquet`, one row per taker order, keyed by
`(market_id, block_number, log_index)` of the order's first fill); a move is identified by `move_id` (hash of market, window, start block, start log
index and direction), and its start is an exact trade (timestamp, block number, log index).

## How the pieces connect

- Price-move detector: done as described above; later pieces join to `moves.parquet` by
  `move_id` or by (market, trade key).
- Trade anomaly model: done as described above. Amber marks unusual orders on the chart and
  in tables; red stays reserved for errors. The reasons list per order (`reasons` column) is what the
  LLM explainer should quote.
- Trader scores: done as described above (`order_markouts.parquet`, `wallet_scores.parquet`).
- Wash trading and linked wallets: done as described above. `detect-wash` writes `market_wash.parquet`,
  `wash_pairs.parquet`, `wash_clusters.parquet`, `wash_edges.parquet`, `wallet_links.parquet`,
  `wallet_wash.parquet` (wallet, wash_usd, wash_share, cluster_id, linked_group_id; the wallet profile endpoint
  joins it) and `eval/wash_eval.json`. The Wash pages and the market page's "reported vs wash-adjusted volume"
  read them. Funding links (Polygon RPC) are the next step.
- LLM move explainer: takes a detected move (`/api/moves/{id}` already returns its top wallets,
  first trades and 1-minute prices) plus the trades around it and returns text, served by a new API
  route and shown on the move page.
- Wallet pages came with the trader scores. The evaluation page and write-up: a React route over the `/api/eval/*` endpoints, plus the README, `docs/WRITEUP.md` and `docs/DEMO.md`.

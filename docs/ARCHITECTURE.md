# Architecture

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
- `web/src/`: `pages/` (Overview, Markets, Market, Moves, Move), `components/` (tables, charts, move
  badges), `api.ts` (types that mirror `schemas.py`), `format.ts` (USD, cents, UTC time).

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
derived output; a move is identified by `move_id` (hash of market, window, start block, start log
index and direction), and its start is an exact trade (timestamp, block number, log index).

## Where the next tickets plug in

- Price-move detector (HUB-44): done as described above; later pieces join to `moves.parquet` by
  `move_id` or by (market, trade key).
- Trade and trader anomaly models, wash-trading (HUB-45, HUB-46): feature tables built from the
  `trades` view, with scores written to `data/derived/` (not next to `market_stats`); the chart's
  marker layer shows them. Red/amber stay reserved for these.
- LLM move explainer (HUB-47): takes a detected move (`/api/moves/{id}` already returns its top wallets,
  first trades and 1-minute prices) plus the trades around it and returns text, served by a new API
  route and shown on the move page.
- Wallet pages (HUB-48) and the evaluation page (HUB-49) are new React routes using the same API.

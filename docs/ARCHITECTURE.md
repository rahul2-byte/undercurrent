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
                                              │  read-only connection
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
- `web/src/`: `pages/` (Overview, Markets, Market), `components/` (tables, chart), `api.ts`
  (types that mirror `schemas.py`), `format.ts` (USD, cents, UTC time).

## Conventions

- Times are unix seconds in UTC everywhere in the API; the website formats them as UTC.
- Prices: raw `price` is the price of the token traded; `yes_price` is the same trade on the
  YES scale (`1 - price` for NO trades). Charts and stats use `yes_price`.
- Focus markets: short-horizon crypto "Up or Down" markets are flagged `is_focus = false` and
  left out of lists and bars by default ([decision 0003](decisions/0003-focus-markets.md)).
- 1-hour bars are not stored; they are computed from the 5-minute bars on request.
- Trade paging uses an opaque `cursor` encoding (timestamp, block, log index) of the last row, so
  pages have no gaps or repeats even when many trades share a second.

## Where the next tickets plug in

- Price-move detector (HUB-44): reads `bars` (or `trades.yes_price`), writes a `moves` table in
  the warehouse build; the API gets `/api/markets/{id}/moves` and the chart shows them as markers.
- Trade and trader anomaly models, wash-trading (HUB-45, HUB-46): feature tables built from the
  `trades` view, with scores stored next to `market_stats`; the chart's marker layer shows them.
- LLM move explainer (HUB-47): takes a detected move plus the trades around it and returns text,
  served by a new API route and shown on the market page.
- Wallet pages (HUB-48) and the evaluation page (HUB-49) are new React routes using the same API.

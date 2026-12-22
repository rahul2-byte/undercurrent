# Architecture

One Python package, one command per step, files between the steps. Nothing calls anything "sideways": each step reads what the steps before it wrote.

```
download_data.py ─► data/raw/          two windows of the public archive, as parquet
build-warehouse  ─► warehouse.duckdb   facts: trades (a view), markets, bars, stats
detect-moves     ─► derived/moves.parquet
score-trades     ─► derived/trade_scores.parquet, models/trade_models.joblib
score-wallets    ─► derived/order_markouts, wallet_scores, wallet_scores_adjusted
detect-wash      ─► derived/market_wash, wash_*, wallet_links, wallet_wash
explain          ─► derived/explain/packs.parquet
every step       ─► derived/eval/<name>.json     its test results, read by the Results page

live, replay     ─► data/live/<run>/   live.db (SQLite), trades/<hour>.parquet, checkpoint.pkl
serve            ◄─ all of the above, read-only ─► /api/... ─► web/
```

## Code map (`src/undercurrent/`)

| Folder | What it does | Start reading at |
|---|---|---|
| `warehouse/` | Builds the DuckDB file; repairs the 2024 block times | `build.py` |
| `moves/` | Finds price moves and tests the detector with planted jumps | `core.py` |
| `trades/` | Scores orders, forecasts moves, and the one clean test on unseen weeks | `core.py`, `recipe.py` |
| `wallets/` | What each order earned later, trader scores, the same with price taken out | `scores.py`, `adjusted.py` |
| `wash/` | Round trips, rings, linked wallets, and the planted patterns that test them | `core.py` |
| `news/`, `explain/` | Headlines matched to moves; the timeline, rules and checks | `news/match.py`, `explain/rules.py` |
| `live/` | Reads the chain, runs the detectors in memory, writes the prediction threads | `runner.py`, `engine.py`, `threads.py` |
| `api/` | One file per page group; `evaluation.py` serves every result file through one route | `main.py` |

In each folder `core.py` is pure numpy that tests call directly, `run.py` is the job around it (chunks, worker processes, memory and disk guards) and `evaluate.py` is its test. The site is `web/src`: one file per page in `pages/`, shared parts in `components/`, and every API type in `api.ts`.

## Rules that hold everywhere

- **Facts and opinions are apart.** The warehouse holds facts; model outputs live in `data/derived/`, so rebuilding one never wipes the other ([decision 0005](decisions/0005-derived-outputs.md)).
- **A missing file is not an error.** The API returns an empty list, or a 404 that names the command to run.
- **Jobs write to a temporary name and rename**, so a stopped job leaves no half file.
- **Live and batch share the maths.** The engine calls the same `moves/core.py`, `trades/core.py` and `wash/core.py`; tests hold its output to the batch output.
- **The engine's checkpoint is the only resume point.** Everything after it is read from the chain again, and posts have fixed ids, so nothing is lost or said twice ([decision 0013](decisions/0013-live-runner.md)).
- **Times** are unix seconds in UTC. **Prices** are on the YES scale (`yes_price`).
- **"Up or Down" crypto markets** are read but left out of lists and predictions (`is_focus`, [decision 0003](decisions/0003-focus-markets.md)).

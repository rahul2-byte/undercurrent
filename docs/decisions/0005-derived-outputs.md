# 0005: Model outputs are derived data, kept apart from the warehouse

## Context
The warehouse (`data/warehouse.duckdb`) holds facts: trades, markets, bars. It is rebuilt from
scratch by `build-warehouse` into a temporary file and renamed over the old one. From the price-move
detector (HUB-44) on, there are also model outputs: moves, trade scores, trader scores, LLM
explanations. If they lived inside the warehouse, every warehouse rebuild would wipe them, and
a model could not be rerun without touching the facts.

## Decision
Model outputs are **derived data**, written as parquet files under `data/derived/`
(`config.derived_dir()`):

- `derived/moves.parquet`: one row per detected move (HUB-44).
- `derived/eval/moves_eval.json`: the evaluation of the detector (parameters, timestamp, numbers).
- `derived/eval/baseline_moves.parquet`: the baseline detector's moves, kept for the evaluation.

Rules:
- Each output is produced by its own command (`detect-moves`, later ones likewise) and can be
  regenerated alone. Files are written to a temporary name and renamed, so a failed run never
  leaves a half-written file.
- `build-warehouse` never touches `derived/`. A model run only reads the warehouse (attached
  read-only) and never writes to it.
- The API reads derived parquet with DuckDB `read_parquet` through its existing read-only
  connection and joins it to `markets` in SQL. The file is looked up on every request, so a
  missing file gives empty lists (and 404 for a single item) instead of an error, and a freshly
  written file shows up without restarting the API.
- Derived files are data: git-ignored like everything under `data/`; tests build tiny fixture
  parquet files in code.

## Consequences
- Rebuilding the warehouse does not invalidate derived files that only depend on stable ids
  (market id, block number, log index). If the trade data ever changes, rerun the models.
- One more place to look when something is stale: `ls data/derived` and the `generated_at`
  field in the eval JSON.
- Later tickets follow the same pattern: a parquet (or JSON) file per output, one command to
  regenerate it, one API module that reads it.

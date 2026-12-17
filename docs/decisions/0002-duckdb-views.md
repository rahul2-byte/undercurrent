# 0002: DuckDB with views over parquet

## Context
We need fast aggregate queries over tens to hundreds of millions of trade rows, on a laptop,
with no server to run. Options: Postgres, SQLite, loading everything into pandas, or DuckDB.

## Decision
Use DuckDB. The `trades` table is a VIEW over `data/raw/trades/*.parquet`, so the 5 GB is read
in place, not copied. Small derived tables (`market_stats`, `bars`, `window_stats`) are
materialised at build time because the website reads them constantly. The API opens the file
read-only.

## Consequences
- No import step and no second copy of the data; the warehouse file stays small.
- DuckDB reads only the columns a query needs and scans parquet in parallel, so a full-table
  aggregate takes seconds. Postgres would need a slow load and much more disk.
- The view stores the absolute path of the parquet files, so moving the data folder means
  rebuilding the warehouse (a few seconds).
- The `trades` view has no index, so looking up one market scans every parquet file. The build
  therefore also writes `trades_by_market`, sorted by (market_id, timestamp, block_number,
  log_index), so a per-market read touches a few row groups. Stats, bars and /trades read from
  it; the `trades` view stays for ad-hoc full scans.
- Lesson from the first full build: one global ORDER BY over 147.7M rows spilled more than 46 GB
  of temp files in 3.5 minutes and nearly filled the disk (the earlier "about the same again"
  estimate was wrong, it was extrapolated from a small sample). Now enforced in code
  (`warehouse/build.py`): the build refuses to start below 25 GB free, DuckDB's
  `max_temp_directory_size` is 15 GB so a runaway build fails with an error, and the spill dir
  and half-built file are removed on success, error and Ctrl-C (tests cover this).
- The sort is done in 16 buckets (`hash(market_id) % 16 = k`), each sorted alone, so every
  market stays contiguous. The table keeps only 13 columns the API and models need; it drops
  transaction_hash (random 66-character strings, about 10 GB at this size), asset_id,
  condition_id, event_id, contract and maker_direction. The /trades endpoint fetches the 100
  hashes it shows from the parquet view using a narrow timestamp range.
- Measured on the full download (162 parts, 147,743,930 trades, 4.9 GB parquet): whole build
  67 s (each sort bucket about 3 s), peak temp 2.9 GB (sampled every 2 s), minimum free disk
  55 GB, final warehouse file 4.3 GB (trades_by_market 147.7M rows, bars 12.6M rows, 800k
  markets). The temp directory is gone afterwards.
- Endpoint timings on the full data, top markets (2.5M trades and the busiest 2026 market):
  /trades first page 160 to 190 ms, next pages 65 to 90 ms (100 or 500 rows), /bars 5m 45 ms,
  1h 10 to 14 ms, market detail 14 to 45 ms, overview 130 ms, market list 160 ms.
- A running API keeps the old file open: restart it after a rebuild to see new data.

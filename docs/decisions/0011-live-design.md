# 0011: Live design: one engine, two sources

## Context
Every detector was built as a batch job over a finished archive. Running live needs trades as they
happen, names for new markets, and detectors that update instead of recomputing everything.
Polymarket's own API is not reachable from the author's location and is not bypassed.

## Facts checked on 2026-12-19
- Public Polygon nodes answer `eth_getLogs` without a key, for current and old blocks, and each log
  carries its block timestamp. A range of 100 blocks works; 2,000 timed out.
- All three exchanges in use emit the same `OrderFilled` event. Two 10- and 100-block samples held
  about 60 to 80 fills per block.
- Only 248 of 5,910 sampled fills (4%) were in markets the 2026-12-14 dataset knows: most live
  markets are newer. Titles of text markets are in the input data of the transaction that creates
  the market, as JSON (`"title"`, `"description"`). Price-feed markets (crypto up/down) have no text,
  only a feed id and bounds.

## Decisions
1. **One batch format** (`live/types.py`) with the warehouse's column names. A warehouse replay and
   the chain follower both produce it. The engine cannot tell them apart.
2. **Parity is the test.** Replayed trades must give the same moves and order scores as the batch
   jobs on the same trades. Decoded chain logs must equal dataset rows for the same blocks.
3. **No hindsight.** A live alert states only what was known at that time. Whether a move held is
   "pending" until 6 hours have passed, then it is updated.
4. **Storage apart from the warehouse**, in `data/live/`: trades as hourly parquet (rolling
   retention), alerts, markets and health in SQLite (WAL), because the API must read while the
   follower writes and DuckDB allows only one writing process.
5. **Models are frozen live.** Retraining is a separate command that keeps the old model unless the
   new one is better on later data.
6. **Local only.** One process on one laptop, no hosting.

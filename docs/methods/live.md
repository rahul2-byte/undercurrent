# Live engine and predictions

## What it answers
Do the detectors work on trades as they arrive, and can the system say a sudden move is coming before it happens, then be checked?

## How it works
1. **Read the chain.** Trades come from the public Polygon chain through keyless nodes, a few blocks behind the head. Each range is checked against a second node.
2. **Decide on event time.** Orders are scored and moves checked when a minute closes, wash rules when an hour closes. Speed of arrival changes nothing, and a restart repeats the same result.
3. **Forecast.** Boosted trees on 21 inputs from the market's last day give the chance of a move within 6 hours.
4. **Open a thread** at 80%, if the market is not already moving. A random active market is drawn as its control.
5. **Update** when the chance changes by 10 points or the price by 3 cents, at most every half hour.
6. **Close** on the result: came true (a move stands for 10 minutes), did not happen (after 6 hours 50 minutes), or not counted (the move had already begun). The market is then quiet for an hour.
7. Each post carries a SHA-256 fingerprint of itself and the post before it.

## Why this way
- **Same code as the batch jobs** for moves, order features and wash rules, so live and research numbers agree.
- **One resume point**, the engine's checkpoint, so no block is skipped or read twice ([decision 0013](../decisions/0013-live-runner.md)).
- **A forecast model of its own.** The 65-input model needs tables the engine does not have.
- **Failures count**, and so do missed moves. Only predictions whose time is up are scored ([decision 0021](../decisions/0021-live-predictions.md)).

## Results
**Forecast on later weeks** (sample of orders): the first warning in a market is right 83% of the time. A "most money in the last hour" rule, speaking about as often, is right 43%.

**Whole loop, replay of 8 to 12 December 2026:**

| | Predictions | Random control markets |
|---|---|---|
| Judged | 327 (198 events) | 328 |
| Came true | 70.0% (64 to 76) | 3.4% (1.5 to 5.5) |

- The model said 83% on average, so it is too sure of itself in the loop. Without 8 December, seen while setting the rules: 67%.
- It announced 21% of moves and missed 981. Half the hits came at least 49 minutes ahead.
- Of 229 hits, 137 were a market being decided, 71 came back, 18 lasted, 3 were not settled.

**Engine checks:**

| | |
|---|---|
| Decoded chain fills against the dataset (44 ranges) | 166,288 of 166,288, no differences |
| Batch moves found live (8 to 11 Dec) | 1,107 of 1,131, all on the same start trade |
| Live move alerts later moved to a later swing / withdrawn | 27% / 8% |
| Fills processed per second / peak memory | 10,448 (about 200x the live rate) / 1.72 GB |
| Delay at the head of the chain, one hour | median 23 s, worst 78 s |
| Killed and restarted replay; later trades changed | same alerts as before |

The parity and crash checks were measured with tools since removed (tag `full-research`).

## What it cannot show
- When a move comes, never which way. It is not a forecast of profit.
- Market names, tuning and market selection in the replay still carry some hindsight.
- The fingerprints show edited posts, not a log rewritten from the start.
- Free nodes give no guarantee. Catching up from the end of the warehouse takes many hours.
- Models and thresholds are frozen. No predictions for crypto "Up or Down" markets.

## Run it
```bash
uv run undercurrent fit-live-forecast                 # the forecast model, about a minute
uv run undercurrent live --quick --history-hours 24   # follow the chain
uv run undercurrent replay --from 2026-12-08 --to 2026-12-13 --name december
uv run python scripts/live_record.py december         # score one run
uv run undercurrent serve                             # the board is the home page
```
Both `live` and `replay` take `--name` and `--fresh`; `replay` also takes `--speed`.
Code in `src/undercurrent/live/`: `runner.py`, `engine.py`, `forecast.py`, `threads.py`, `store.py`, `chain.py`, `source.py`; API in `api/live.py`. Design: [decision 0011](../decisions/0011-live-design.md).

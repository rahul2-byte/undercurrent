# Live engine: would these detectors work on live data?

Code: `src/undercurrent/live/` (`engine*.py`, `replay.py`, `store.py`). Commands: `uv run undercurrent replay --from
2026-12-08 --to 2026-12-12 [--speed max|1|60] [--name replay-demo] [--metadata chain|warehouse] [--fresh]` and
`uv run undercurrent eval-live`. Output: `data/live/<run>/` and `data/derived/eval/live_eval.json` (every number
below). Design: [decision 0011](../decisions/0011-live-design.md).

## Short answer
The computation carries over: replayed block by block, the engine gives the batch jobs' moves and order features for
markets that had reached the size minimum at the time, and processes fills about 200 times faster than they arrive.
Alerts raised before a point in time do not depend on the trades after it. That is **not** the same as free of hindsight:
market names, tuning and market selection still carry some (listed [below](#what-still-carries-hindsight)). Two things
matter to a reader of a live feed: many move alerts are **rewritten** later (the detector joins a later swing to an
earlier move), and a move's **kind is unknown for 6 hours**.

## How it works
- **One engine, one batch format.** `WarehouseReplay` yields whole blocks (5 per batch, cut on a fixed block grid) with
  the columns of `live/types.py`. The engine cannot tell it from a chain follower.
- **The engine says where a source starts.** It passes `source.batches()` the block after the last one in its own
  checkpoint, always, and refuses a batch that repeats or skips blocks or holds fills outside the blocks it claims. That
  checkpoint is the only resume point: a source must not choose from a file of its own.
- **Decisions at event-time boundaries**, on data before the boundary: orders are scored and moves checked when a minute
  closes, wash rules run when an hour closes. So results do not depend on arrival speed, and a restart is repeatable.
- **Same code as the batch jobs.** Moves: `moves.core.detect` on each market's trailing 5 days (the screen before it is
  the detector's own candidate test). Orders: `trades.core.market_features`, `trades.stages.wallet_features`, the saved
  `trade_models.joblib`, `trades.core.build_reasons`. Wash: `wash.core.detect`. Only the grouping of fills into orders is
  written again (the batch does it in SQL); a test holds the two to the same result.
- **Warm start** from blocks before the start only: wallet history, market counts, recent fills and orders, and the moves
  already in progress (remembered, not announced). Cached in `data/live/_warm/`.
- **Alerts.** *Move*: when first confirmed; `pending` until 6 h after it ends, then `information`, `reverted` or
  `resolution` (a resolution is checked again 30 h after). *Order*: unusual score at or above a threshold that would have
  given about 100 alerts a day in the week **before** the start, orders of $1,000 or more. The score says "unusual"; it
  does not predict moves ([trade anomaly](trade-anomaly.md)). *Wash-like*: pair or ring of $500 or more on the current
  UTC day. Trader scores are not updated live: the latest batch score computed before the alert is attached, with the
  date its data ran to.
- **A judged alert stays judged.** A final move changes again only when it goes on after the judgement; a withdrawn one
  comes back only within 30 minutes or with a newer move.
- **Storage** (`store.py`, schema in its docstring): SQLite in WAL mode (`alerts`, `engine_state`, `health`), hourly
  trade parquet kept 48 h, and a checkpoint every 6 h of event time. Alert ids are derived from what the alert is about,
  so reprocessing rewrites rows and never duplicates them.

### What the engine is told about a market
`engine_meta` is one small interface, `lookup(ids) -> {focus, end_ts, question}`, which the chain follower will supply.
`focus` has three states:

| focus | meaning | engine |
|---|---|---|
| yes | analysed | normal |
| no | short-horizon ("Up or Down", the warehouse's rule) or price-feed | no state, no alerts; its orders still count in wallet history |
| unknown yet | no name so far | state is kept, alerts are **held** |

An unknown market is asked about again every minute. If it turns out to be analysed, its held alerts are shown with the
name; if not, they are dropped (and ones already shown are withdrawn). After **30 minutes** a held alert is shown anyway
with `unnamed: true`. `created_ts` is when the alert was shown; `detected_ts` in the payload is when it was found.

Two metadata modes for the replay: **`chain`** (the default) hides market end dates, which the live chain does not
give; **`warehouse`** shows them, to compare with the batch job.

## Results
Replayed: 8 to 11 December 2026, 7,814,850 fills, both modes. Warm start and threshold use trades before 8 December only.

### 1. Chain metadata against warehouse metadata
| | chain | warehouse |
|---|---|---|
| Alerts: move / unusual order / wash-like | 1,208 / 281 / 62 | 1,208 / 281 / 62 |
| Final kinds: information / reverted / resolution | 198 / 334 / 490 | 198 / 334 / 490 |
| Withdrawn move alerts | 100 | 100 |
| Move delay, median / p90 | 171 s / 35 min | 171 s / 35 min |
| Move alerts per day, 8 to 11 Dec | 279, 280, 266, 383 | 279, 280, 266, 383 |

The two runs give the same 1,551 alerts with the same status and kind, so **no resolution was mislabelled as information
for lack of an end date** and no past-only replacement rule is proposed. The reason: at the 6 h check the data ends
within 24 h of the move anyway, so the end date adds nothing; only the 30 h recheck can use it, and in these days it
changed no verdict. That recheck only happens for moves that ended 30 h or more before the replay did, so this rests on
less than three days of moves.

### 2. Parity with the batch jobs
**Moves.** Compared: every batch move starting in the four days, against live move alerts **not withdrawn** by the end
(100 withdrawn alerts are left out). Same numbers in both modes.

| | |
|---|---|
| Batch moves / live moves | 1,131 / 1,107 |
| Matched, all on the **same start trade** | 1,107 |
| Live moves not in batch | 0 |
| Recall over **all** batch moves | 97.9% (24 missed) |
| ... 23 in a market still below 200 trades or $10,000 at the time (batch judges on whole-period totals) | |
| ... 1 visible only after the replay ended | |
| Recall leaving out the 23 below the minimum | 99.9% |
| Same kind, among the 1,021 whose kind is final | 99.5% (4 reverted became information, 1 information became resolution) |
| Size difference | 0 for at least 99%, at most 0.2 points |

**Order scores** (`trade_scores.parquet`): batch has 1,001,438 orders, live scored 765,201 (76%), and none that batch lacks.
236,234 of the other 236,237 were in a market still below the minimum when the order arrived; batch knows the market
reached it later. On the scored orders the unusual score agrees within 1e-6 for 99.998% (largest difference 0.013), the
pre-move probability for 99.2% (largest 0.005), and the reasons are identical for 99.9997%.

**Order features** (38,030 orders of 200 markets, batch code run again): 18 of 20 features are identical or differ only by
floating-point noise (under 1e-12). `is_buy` differs on 2 orders, most likely ties between buy and sell USD. `log_prior_markets`
differs on 4.1% of orders, by at most 0.0036. That is the price of the memory rule below: (wallet, market) history is kept
only for markets traded in the last 30 days (last day for short-horizon ones), and 516 analysed markets idle for longer
traded again, most likely counting as new to their old wallets.

**Wash-like USD**, on analysed markets the engine saw: batch $219,754, live $240,821. 99.97% of the batch amount is also
flagged live; live flags $21,127 more, in 136 markets against 97 (96 in both). The window explains it: live judges a pair
on the UTC day, the batch job on its whole history in the market. (The batch side was recomputed; it reproduces
`market_wash.parquet` exactly.)

### 3. What a live user would have seen
| Alerts per day | 8 Dec | 9 Dec | 10 Dec | 11 Dec |
|---|---|---|---|---|
| Moves | 279 | 280 | 266 | 383 |
| Unusual orders | 65 | 71 | 71 | 74 |
| Wash-like | 18 | 17 | 20 | 7 |

Delays are over the **alerts raised** (withdrawn ones included). Moves that were never alerted have no delay here; see
recall above.

| Delay (event time) | median | p90 | p99 |
|---|---|---|---|
| Move: start trade to first alert (1,208) | 171 s | 35 min | 2.0 h |
| Move: start trade to the alert first showing its final start (1,108) | 229 s | 36 min | 2.0 h |
| Unusual order (281) | 29 s | 53 s | 59 s |
| Wash-like, hourly pass (62) | 58 min | 2.5 h | 10.4 h |

Of 1,208 move alerts:
- **324 (27%) had their start moved to a later swing.** The detector merges moves whose candidate windows touch, so a
  later, usually bigger swing replaces the one that was alerted. One move stays one alert, so this arrives as an
  **update**, not a new alert. The payload carries `restarted: true`; a feed should show it as news.
- **100 (8%) were withdrawn**: 75 merged into another move, 25 no longer detected.
- 7 had their kind changed after it was first set; 86 were still pending when the replay ended.
- Final kinds of the other 1,022: **information 19%, reverted 33%, resolution 48%**. So about one alert in five was still a
  move 6 hours later and not the market resolving.
- 11 of the 62 wash-like alerts were withdrawn by a later pass.
- No alert was held for a name: the warehouse knows every market in these days. The unknown-market path is covered by
  unit tests only.

The unusual-order alerts keep the batch finding: they are unusual, not predictive.

**A reopened alert, fixed.** An earlier version reopened one move alert 3.4 days after its start. Days later the detector
ran again on a 5-day window in which that move had less volatility history than the 3 days it needs, and its end flipped
between two trades; the engine read the later one as the move going on. A final alert now ignores a re-run unless trades
after the judgement extend the move. A regression test covers it, and the replay has no reopened alert.

### 4. Speed and memory
| | |
|---|---|
| Fills per second processed | 10,448 (12,100 to 12,900 in earlier runs of nearly the same code; other jobs shared the machine) |
| Live rate assumed (40 blocks a minute, 80 fills a block) | 53 fills/s |
| Margin | about 200x |
| Slowest minute of event time (includes hourly passes) | 1.0 s of processing |
| Peak memory: engine / cold warm start | 1.72 GB / 1.76 GB (earlier version: 2.71 / 2.70) |
| Warm start: uncached / cached | 45 s / 5 s |

**What dominated the 2.71 GB, and what changed:**

| Part | before | after |
|---|---|---|
| DuckDB buffers kept after the replay's first scan of block numbers | about 420 MB | given back (that connection is closed) |
| Recent fills and orders, per market | 418 MB at the start, in arrays that doubled when full | 396 MB at the end, growing by a quarter |
| Wallet history, 726,000 wallets | about 160 MB (a dict) | 20 MB (sorted arrays) |
| Writing a checkpoint | about 200 MB extra: every buffer copied | 120 to 160 MB extra |
| Wash buffer and addresses | held short-horizon markets too (59% of fills) | analysed markets only |
| (wallet, market) pairs | 62 MB, chosen using end dates | 133 MB at the end, chosen on the past only |

Effect on features: none from the wallet arrays; the pair rule is the `log_prior_markets` difference in section 2. No
wallet is dropped.

**Growth on a long run**, from the counts at the start and end of the four days: per day 3,100 new wallets, 455,000 new
pairs, 7,800 new analysed markets and 3,600 skipped ones, about **12 MB a day** at the replay's fill rate and **28 MB a
day** if all of it scales to the live rate. Pairs and market objects are only trimmed by a restart, which warms up again.

**The live rate costs more than this replay.** Recent fills and orders cover a fixed time, so they grow with the rate:
at 80 fills a block instead of 34 they would take about 0.5 GB more, for a peak of **about 2.3 GB**, if analysed markets
grow like the rest. The replay source's own buffers (about 0.2 GB) would not be there. This is a projection; it has not
been measured.

### 5. Later trades change nothing earlier
Two 8-hour replays, one with 203,017 fills changed or dropped after a cut at 5 h 07 min: the 103 alerts raised before the
cut are identical, in every column, at the cut. After it the two differ (15 against 248 further alerts), so the change did
reach the engine. A unit test does the same with two warehouses that differ only after the cut, which also covers the warm
start. This shows that alerts do not depend on later **trades**, and nothing more.

### 6. Crash recovery
A 10-hour replay killed with `SIGKILL` 6.5 hours in and restarted from its checkpoint gives the same 130 alerts, identical in
every column, and the same 727,559 stored trades as the uninterrupted run. Unit tests also kill the process at each write
boundary, before the first checkpoint and after one, with the same result every time: before the parquet write, before
and after its rename, after pruning (before the SQLite commit), after the commit (before the checkpoint), and before and
after the checkpoint's rename. They simulate a killed process, not a power cut; for that, files are synced before their
rename and the database before the checkpoint.

Restart and blocks, with a fake source that keeps a resume file of its own (ahead of the engine's checkpoint): the engine
asks it for the block after the checkpoint; a source that resumes from its own file instead, repeats a batch, skips one
or overlaps is refused.

## What still carries hindsight
- **Names and the focus flag** come from a later snapshot of the market table, in both modes. Live, a name can arrive late
  or never.
- **End dates** too, in `warehouse` mode only.
- **Tuning:** the move detector's parameters were chosen on a 20% sample of markets that includes these days.
- **Market and score selection:** the batch outputs used as reference, the threshold week's scores and the trader scores
  were computed for markets chosen with whole-period totals.
- **The period:** four consecutive days (8 to 11 Dec 2026), after the trade models' training and calibration data.

## What a live run still lacks
- Joining the chain follower, which has to supply trades and market names through `engine_meta`, and a command that runs
  the engine on it.
- A kill before the first checkpoint starts again from the start block and rebuilds the run's output; later, up to 6 h of
  blocks are read again.
- The warm start reads the warehouse, which ends on 13 Dec 2026. Starting on today's chain needs the gap filled first.
- `health.queue` is always 0 (a source cannot report one through `TradeSource`); `lag_s` is 0 at full speed.
- Models and thresholds are frozen; nothing retrains.

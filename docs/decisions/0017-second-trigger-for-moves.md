# 0017: A second trigger for large moves: built, tested, not switched on

## Context
The move detector loses to the simple rule ("10 points in 30 minutes") on planted jumps of 10 to 20
points. A look at the 159 such jumps it missed on the `tune` markets (10 planted jumps per market):

| Why it was missed | Missed | of which the simple rule found |
|---|---|---|
| No volatility scale: fewer than 30 price changes in the last 3 days | 76 | 55 |
| z-score below 6 (noisy market); 48 of these 66 had z of 3 or more | 66 | 48 |
| Fired, but the refined move was under 5 points or had too little money | 11 | 11 |
| Move found, but its start was too far from the planted one | 5 | 3 |
| Volume or trade floor | 1 | 0 |

## What was built
New `MoveParams` fields, all off by default (the default moves are identical to before). The variant
is `core.SECOND_TRIGGER`: a change of at least **10 points within 30 minutes**, still there in the
**last 3 minutes that had trades**, needs only **z >= 2** instead of 6. The usual floors ($300 and 3
trades) apply. Only data up to the trigger minute is used. The live engine calls the same functions,
so it would follow.

## How it was chosen (`tune` markets only)
`uv run scripts/tune_moves.py --second-trigger`. Same planted jumps for every row. "All markets" counts
lasting (`information`) moves found in a no-jump copy of every market, short and thin ones too.

| Setting | Found (all) | Found (10-20 pp) | Lasting false alarms, control slices per market-day | All markets, change |
|---|---|---|---|---|
| Current | 62.2% | 69.9% | 0.0156 | 0 |
| z >= 2, no hold | 67.9% | 78.4% | 0.0295 | +40% |
| **z >= 2, hold 3 (chosen)** | **66.3%** | **76.9%** | **0.0178 (+14%)** | **+9%** |
| z >= 3, hold 2 | 65.8% | 76.0% | 0.0183 | +11% |
| History needed 30 -> 10 changes | 69.5% | 78.6% | 0.0160 | **+41%** |
| Stand-in scale where history is short, hold 3 | 71.5% | 84.9% | 0.0180 | **+102%** |

The two settings about missing history looked best on the control slices. That was a blind spot: the
slices only come from long, busy markets. On all markets they add 41% to more than 200% lasting false
alarms, so they were dropped. A money floor of $1,000 and 10 trades lowered the gain without need.
The chosen row has the most jumps found among those within +20% on both false-alarm counts.

## Result (locked, each run once)
`uv run scripts/eval_move_variant.py --split eval|unseen --out FILE.json`. `eval` is the 80% of
markets kept apart from tuning (7,798 planted jumps). `unseen` is the window of
[decision 0016](0016-an-untouched-test.md), 1 September to 14 October 2026 (3,759 planted jumps).
Ranges are 95%, from resampling markets.

| Planted jumps found | Simple rule | Current | Variant | Variant minus current |
|---|---|---|---|---|
| eval, all | 59.2% | 61.2% | 65.5% | +4.3 (3.6 to 4.9) |
| eval, 10-20 pp | 77.3% | 65.7% | 73.6% | +8.0 (6.6 to 9.3) |
| unseen, all | 59.5% | 60.9% | 63.4% | +2.5 (1.8 to 3.3) |
| unseen, 10-20 pp | 80.2% | 64.2% | 69.4% | +5.1 (3.7 to 6.8) |

| False alarms per market-day, no-jump slices | Simple rule | Current | Variant |
|---|---|---|---|
| eval, all kinds | 1.137 | 0.235 | 0.243 |
| eval, lasting | - | 0.0152 | 0.0178 (+17%; difference 0.0015 to 0.0039) |
| unseen, all kinds | 1.192 | 0.248 | 0.256 |
| unseen, lasting | - | 0.0159 | 0.0178 (+12%; difference 0.0005 to 0.0035) |

On a no-jump copy of every market the variant adds 12% (eval) and 11% (unseen) lasting false alarms.

On real trades (all markets of the split):

| Moves | eval, current | eval, variant | unseen, current | unseen, variant |
|---|---|---|---|---|
| information | 4,225 | 5,179 | 2,526 | 2,972 |
| reverted | 6,559 | 7,388 | 4,862 | 5,399 |
| resolution | 8,591 | 8,704 | 7,313 | 7,403 |

The variant's extra `information` moves point to the final winner **more** often than the ones both
find: 75.8% against 65.6% on eval (difference 10.2 points, 7.1 to 13.3) and 76.5% against 68.2% on
unseen (8.3 points, 4.0 to 12.5).

## Decision
**Keep the current detector as the default.** Decision 0016, written before these results, lets a
variant replace it only if it finds clearly more planted jumps *without more* lasting false alarms.
The first part holds. The second does not: they rise by 11 to 17%, and the difference is above zero
in both tests. The simple rule also still finds more jumps of 10 to 20 points.

The trade is not a bad one (the extra moves pass the winner check well), so the variant stays in the
code, one argument away. Switching it on means re-running `detect-moves` and everything built on the
moves.

## Limits
- The winner check is a sanity check: prices drift toward the winner anyway.
- Planted jumps shift prices only; they carry no burst of trades.
- The `eval` markets have been used before (decision 0006); the unseen window had not.
- The variant was not run through a live replay.

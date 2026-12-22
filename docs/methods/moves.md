# Price-move detector

## What it answers
When did a market's price really move, how big was it, and which trade started it? Every later piece (trade labels, the explainer, the live referee) builds on this list.

## How it works
1. Take markets with at least 200 trades and $10,000 volume in a window: 32,897 market-windows, 53.96M trades.
2. Build a 1-minute YES-price series (volume-weighted). Carry the last price over a gap of at most 30 minutes.
3. Look at the change in logit price, `log(p / (1 - p))`, over 5, 30 and 120 minutes.
4. Divide by a robust volatility: 1.4826 x median absolute deviation over the previous 3 days (floor 0.04).
5. A point fires if |z| >= 6, the price changed by at least 5 points, and at least $300 and 3 trades are inside the horizon.
6. Merge firings of the same direction that overlap or lie within 5 minutes.
7. Date the start on the trades: the first trade after the last one still inside the pre-move price band.
8. Require $50 traded at the new level in the first 30 minutes.
9. Label the kind: `resolution` (the market ending, price beyond 95c or 5c), else `reverted` (under 30% of the move left 6 hours later), else `information`.

Result: 24,305 moves in 12,591 markets: 5,336 `information`, 8,233 `reverted`, 10,736 `resolution`.

## Why this way
- **Logit.** 5 points at 50% and at 97% are very different events. In logit space one threshold works for all prices.
- **Median-based scale.** A market's own past jumps would inflate a standard deviation and hide the next jump.
- **Three horizons.** A jump shows at 5 minutes; a slow climb only over hours.
- **Start from trades.** Minutes say that the price moved. Only trades say which trade moved it.

Parameters were tuned on 20% of markets, and every number below is from the other 80% ([decision 0006](../decisions/0006-move-parameters.md)).

## Results
There are no labels, so two stand-ins, each next to a baseline: a change of 10 points within 30 minutes.

**Planted jumps** (7,853 jumps of known size in quiet stretches of real series):

| | Detector | Baseline |
|---|---|---|
| Recall, all jumps | 61.1% | 59.0% |
| Recall, 0.2 to 0.4 logit | 29.4% | 15.3% |
| Recall, 10 to 20 points | 65.9% | 78.0% |
| Instant steps dated to the exact trade | 93.9% of hits | 0% |
| False `information` moves per market-day, data with no jumps | 0.014 | 1.13 (all its alarms) |

Overall the detector does not find more than the fixed rule. It wins on small moves and dating, and it is far quieter.

**Winner check** (closed markets). 65.6% of `information` moves point toward the eventual winner. Random windows of the same length do so 52.1% of the time, because prices drift. The excess is +13.6 points, and +7.5 for moves ending more than 24 hours before the last trade.

A second trigger for the missed 10 to 20 point jumps was tested and turned down ([decision 0017](../decisions/0017-second-trigger-for-moves.md); code in tag `full-research`).

## What it cannot show
- Jumps after a quiet gap longer than 30 minutes have no reference price and are missed.
- A spike and its reversal count as two moves.
- Planted jumps shift the price only. They have no trade-flow signature.
- Only markets with at least 4 days of trading were evaluated, and there is no test on another time period.
- A kind is a description, not an explanation.

## Run it
```bash
uv run undercurrent detect-moves
```
Code in `src/undercurrent/moves/`: `core.py` (method), `run.py` (batch job), `evaluate.py`.
Output: `data/derived/moves.parquet` and `eval/moves_eval.json`.

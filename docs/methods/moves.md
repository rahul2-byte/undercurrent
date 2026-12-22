# Price-move detector

> **The 2024 clock.** The tables below were measured before the source's wrong 2024 timestamps were
> repaired. The repaired headline numbers are in the README and on the Results page, and
> [decision 0020](../decisions/0020-real-block-times.md) compares the two. No conclusion changed.

Code: `src/undercurrent/moves/` (`core.py` the method, `run.py` the batch job, `evaluate.py` the
evaluation). Output: `data/derived/moves.parquet` and `data/derived/eval/moves_eval.json`
([decision 0005](../decisions/0005-derived-outputs.md)). Command: `uv run undercurrent detect-moves`.
Numbers below are from the run recorded in `moves_eval.json` (see its `generated_at`).

## The problem
Every later piece (trade anomalies, trader anomalies, the explainer) hangs off "the price of this
market moved at this moment". So we need a list of moves that is (a) not full of noise, (b)
comparable across a 98% market and a 50% market, and (c) precise about the start: the explainer
wants to say "trading began N minutes before the move was visible", which needs the *trade*
that started it, not a minute bucket. There are no labels, so the method is judged against two proxies
(below) and a baseline.

Universe: focus markets ([decision 0003](../decisions/0003-focus-markets.md)) with at least 200 trades and
$10,000 volume in a window: **32,897 (market, window) pairs, 53.96M trades** (2,971 election 2024,
29,926 recent 2026; each market sits in exactly one window). Both thresholds are config values.

## The method
1. **Series.** Per market, a 1-minute YES-price series: VWAP of `yes_price` per minute (token-weighted),
   stored sparsely; the last price is carried forward over a gap of at most 30 minutes, never longer.
2. **Candidates.** For horizons h = 5, 30, 120 minutes take the change in logit
   `dL = L(t) - L(t-h)`, with `L = log(p/(1-p))` and `p` clipped to [0.01, 0.99]. Scale it by a
   robust volatility `sigma_h = 1.4826 x MAD` of the same change over the previous 3 days (floor 0.04
   logit), giving `z = dL / sigma_h`. A point is a candidate if `|z| >= 6`, `|dp| >= 5 pp`, and at least
   $300 and 3 trades traded inside the horizon.
3. **Merge.** A candidate at t covers the interval [t-h, t]. Intervals of the same direction that
   overlap or lie within 5 minutes of each other (across horizons) are one move. The move ends at
   the first minute (3-minute median) within 10% of the peak change.
4. **Block-exact start.** Back to the trades: take the band `median +- max(3 x 1.4826 x MAD, 0.1 logit)`
   of the trade prices in the hour before the first firing window (moved back 30 minutes). The start
   is the first trade after the last trade still inside the band (3-trade running medians, so one
   stray trade cannot move it). We store its timestamp, block number and log index.
5. **Describe.** Size (pp, logit), best `z` and the horizon that gave it, USD, trades and distinct
   wallets in [start, end], price 1 h and 6 h after the end (cut where the market settles beyond
   95c/5c), `retained = (p_6h - p_before)/(p_end - p_before)`, and a kind: `resolution` (near the
   market's end date or last trade, price beyond 95c/5c and the median later trade still there),
   else `reverted` (retained < 0.3), else `information`. A move must also have $50 traded at the new
   level in its first 30 minutes (this removes one-cent-trade "moves" in dead markets).

Result: **24,323 moves** in 12,591 markets: 5,355 `information`, 8,236 `reverted`, 10,732 `resolution`.
The start was found by the band test for 96.3%, by a band around the price at the anchor for 3.3%
(a move that is itself the reversal of a spike), and fell back to the anchor for 0.4%.
Runtime 13 s for detection (3 worker processes), about 33 s wall-clock with the evaluation; peak memory 2.3 GB
(detection, process tree) and 3.5 GB (evaluation).

## Why these choices
- **Logit.** A probability is bounded, so "5 points" means different things at 50% and at 97%.
  In logit space moves are comparable and roughly additive, so one threshold works for all prices.
- **Robust z (MAD), not standard deviation.** A market's own past jumps would inflate a standard
  deviation and hide the next jump; the median-based scale ignores them. The trailing window ends at
  least h minutes before the point tested, so the move being tested is not part of its own yardstick.
  The floor stops quiet markets (price stuck on one tick) from giving enormous z-scores.
- **Three horizons.** A sudden jump shows at 5 minutes; a steady climb never exceeds the threshold
  over 5 minutes but does over 2 hours. Dropping the 120-minute horizon cost 4 points of recall
  in the sensitivity sweep.
- **Start from trades.** The minute series says *that* the price moved; only trades say *which trade*.
  Median-of-3 makes the start robust to a single stray trade.
- **Persistence and kinds.** Many spikes (a thin market's single trade) disappear within hours; the
  `retained` ratio separates them from information that stuck. Kinds are labels, not accusations.

## Evaluation
No labels exist, so two proxies, both reported next to a **baseline**: a fixed `|dp| >= 10 pp within
30 minutes`, no logit, no volatility scaling, no volume floor. Markets were split by hash: 20% were
used only for tuning ([decision 0006](../decisions/0006-move-parameters.md)), the other 80% for the numbers below
(different seed).

**1. Synthetic jump injection.** On 2,186 eligible pairs (at least 2,000 trades and 4 days) of
1,288 distinct markets, 7,798 jumps of known size were injected at random trades in stretches where the
detector found no real move (and with at least 10 trades and $500 in the next hour): every price
after the trade is shifted by `delta` logit, ramped in over 0-900 s (20% are instant steps). Real
trade times and sizes are kept. A hit = same direction, start within [-30 min, +ramp+60 min].

| Injected jump (logit) | n | Detector recall (95% CI) | Baseline recall |
|---|---|---|---|
| 0.2 - 0.4 | 1,541 | 28.5% (26.3-30.8) | 15.8% |
| 0.4 - 0.7 | 1,579 | 52.2% (49.8-54.7) | 56.2% |
| 0.7 - 1.2 | 1,547 | 68.1% (65.8-70.4) | 70.1% |
| 1.2 - 2.0 | 1,566 | 76.4% (74.3-78.5) | 75.6% |
| 2.0 - 3.5 | 1,565 | 80.6% (78.5-82.5) | 77.6% |
| **All** | 7,798 | **61.2%** (60.2-62.3) | 59.2% |

By realised size: 5-10 pp 46% vs 25% (baseline); 10-20 pp 66% vs 77%; 20-40 pp 75% vs 79%;
40+ pp 81% vs 78%. By liquidity (trades in the following hour, terciles) recall is flat (61-62%).
Intervals are Wilson intervals and treat injections as independent; they share markets, so read them as
somewhat optimistic. **Honest reading:** overall recall is about the same as the baseline. The detector
wins on small moves (it scales to the market and works in logit) and loses at 10-20 pp, where the
baseline has no volume or volatility filter to fail.

| Start-time error | Detector | Baseline |
|---|---|---|
| Instant steps: exact start trade | 94% of hits (error 0 s, 0 trades; n=989) | 0% (median error 1,244 s, 12 trades) |
| All jumps (ramps included), median / p90 absolute | 159 s / 853 s; 1 / 9 trades | 1,380 s / 1,718 s; 6 / 37 trades |
| Without the trade-level refinement (first firing window) | 1,423 s / 6,988 s | n/a |

With a ramp the price leaves the pre-move band only part-way through the ramp, so the start trails the
ramp's onset; that is why the all-jump error is not 0 (the true start of a ramp is a matter of definition).

**False alarms per market-day** (12,359 market-days in 6,540 slices; lower is better):

| Series | Detector, all kinds | Detector, `information` only | Baseline |
|---|---|---|---|
| Real data, untouched (upper bound: includes real news) | 0.291 | 0.085 | 0.625 |
| No-jump null (constant level, heavy-tailed noise with the real series' own volatility) | 0.235 | **0.015** | 1.137 |

In the null almost every alarm is a noise spike that vanishes within hours, i.e. labelled `reverted`;
only 188 of 2,901 are `information`. The null is harsher than reality for the baseline (it fires
more than on real data), so treat the ratio as indicative.

**2. Resolution-direction check** (closed markets with a known winner). Share of moves that point toward the
eventual winner. Confidence intervals resample **markets**, not moves (moves in one market are not
independent). Two nulls that keep market structure:
(a) *market-flip*: among markets with 2+ moves, flip all of a market's directions together at random (a
plain within-market shuffle of directions cannot work: it leaves the share unchanged by construction);
(b) *random-time placebo*: for each `information` move, up to 50 random windows of the same length in
the same market, at least 30 minutes from any detected move; among those whose price change is at
least 5 pp, the share pointing toward the winner. (b) answers the obvious objection that prices drift
toward the winner as a market ages.

| Moves | Moves / markets | Observed (95% CI) | (a) market-flip null (95%) | (b) placebo (95% CI) | Excess over placebo (95% CI) |
|---|---|---|---|---|---|
| Detector, `information` | 4,999 / 3,112 | 65.7% (64.2-67.0) | 50.0% (47.8-52.3), on the 917 markets with 2+ moves: observed 64.7% | 52.5% (51.0-54.1), 6,689 windows | **+13.1 pp (10.9-15.3)** |
| Same, ending > 24 h before the last trade | 2,342 / 1,184 | 61.1% (59.0-63.1) | 50.0% (47.2-52.8), 468 markets: observed 61.7% | 53.9% (52.0-55.8), 3,454 windows | **+7.2 pp (4.3-10.0)** |
| Detector, all kinds | 23,781 / 12,365 | 61.9% (61.4-62.3) | 50.0%; 6,942 markets with 2+: observed 53.1% | n/a | n/a |
| Baseline, all moves | 108,655 / 28,549 | 52.1% (52.0-52.3) | 50.0%; 24,835 markets with 2+: observed 50.6% | n/a | n/a |
| Baseline, ending > 24 h before the last trade | 27,323 / 4,320 | 51.5% (51.1-51.9) | 50.0% | n/a | n/a |

Reading it: drift alone explains a little (random windows point toward the winner 52-54% of the time),
but the detector's `information` moves beat that by 13 points overall and 7 points when restricted to
moves well before the market's end; both excesses are significant when markets are resampled. The
excess shrinks away from resolution, as drift-plus-news would predict, so part of the headline number
is still late-market behaviour. It is a sanity check, not proof that the moves carry unusual
information. The placebo uses only windows with a 5 pp change, which are rarer in quiet periods than in
the moves themselves, so it is not a perfect match in volatility.

## Optional second trigger (off by default)
On planted jumps of 10 to 20 points the detector finds fewer than the baseline, because the market has
no volatility scale yet or is noisy enough to keep z under 6. `core.SECOND_TRIGGER` adds a second way
to become a candidate: at least 10 pp within 30 minutes, still there in the last 3 minutes that had
trades, with z >= 2. Merge, start and kind are unchanged. On the `eval` markets it finds 65.5% of
planted jumps instead of 61.2% (10-20 pp: 73.6% instead of 65.7%, baseline 77.3%), with 17% more lasting
false alarms (0.0178 instead of 0.0152 per market-day). That is why it is not the default. The numbers,
including the unseen window, are in [decision 0017](../decisions/0017-second-trigger-for-moves.md).

## Limitations
- The 30-minute carry limit means illiquid markets are only seen while trading; jumps after a quiet
  gap have no valid reference price and are missed. Recall is conditional on a tradable site
  (10 trades and $500 in the next hour; $50 in 30 minutes).
- Sports and in-play markets swing both ways; many of their moves are `reverted` by construction.
  Near resolution prices wobble around the 5c/95c thresholds, so a few resolution moves are labelled
  `information`.
- A spike and its reversal are two moves (one `reverted`, one in the other direction).
- The injection is a constant shift of a real series: it has no trade-flow signature (clustered
  large trades), so it tests the price side only. Clustered standard errors would be wider.
- Evaluation covers pairs with at least 4 days of trading, i.e. older, more liquid markets; 93% of the
  universe's pairs are shorter-lived and unevaluated.
- Two windows of data, one election and one calm period: no out-of-time test.

## Next
Trade-level features per move (size clusters, wallet concentration), a regression of z on
news arrival once the explainer exists, a proper time-split evaluation when more windows arrive, and
replacing the carry-forward limit with an order-book-aware reference price if book data become available.

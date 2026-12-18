# 0007: Trade anomaly model: order grouping, label definition, split and feature choices

## Context
The trade anomaly model scores every trade for how unusual it is and how much it looks like flow that came before
a price move. There is no ground truth ("which order was suspicious"), the unit of analysis is not
given by the data, and a wrong choice of label or split would make the numbers look better than
they are. The method is in [methods/trade-anomaly.md](../methods/trade-anomaly.md); this file keeps
the decisions and the evidence for them.

## Decisions

**1. The unit is a taker order, grouped by (market, block, taker, direction on the YES scale).**
The data has one row per fill (per maker order matched); one taker order that sweeps five levels is
five rows. The first design grouped by (market, block, taker, `taker_direction`, `nonusdc_side`).
Checked on 30 sampled markets against the raw files (which carry the transaction hash): within one
transaction a taker never appears twice with different YES directions (0 of 1,398 transactions), but in
103 of 1,398 the same taker has *both* `BUY token1` and `SELL token2` rows (or the NO/YES mirror),
which are the same order matched against sellers of YES and buyers of NO at once. Both push the YES
price the same way, so the order is keyed on the **YES direction** (buy YES or sell NO = +1) instead
of the (direction, side) pair. Grouping by block rather than transaction (the warehouse has no
transaction hash) merges two separate transactions of one taker in one block in about 2.6% of
groups; that is accepted and documented. There are no maker-equals-taker "exchange summary" rows in
the data (0 of 36,951 sampled rows). Result: 61% as many orders as fills.
The order key is `block_number << 20 | first log_index`; `(block, log_index)` is unique over all
147,743,930 fills (checked), so the key joins the market-side and wallet-side computations.

**2. Features use only the past, enforced by tests.** Rolling windows are built from prior indices
(the window of order i ends at i-1) and cumulative sums read at i exclusive. Block timestamps are
not strictly monotone in chain order (a few dozen orders are up to ~3 minutes "early"), so time
windows use the running maximum of timestamps, which is sorted and depends on the past only.
Tests change later orders/trades and require every earlier feature to stay identical (pure
functions, the wallet SQL and the market stage through the warehouse), plus a negative control that
shows the check fails for a feature that uses the whole series.

**3. `end_date` is not a feature.** It comes from a later snapshot of the market table, not from the
time of the order. Evidence that it carries hindsight: for 74% of eligible markets it lies within 24 h
of the last trade, and for 57% it is *before* the last trade (the market kept trading after its
"end"), i.e. it was often updated to the actual closing time. Without a point-in-time history of the
field we cannot tell a scheduled end from a corrected one, so "hours to end" would be a probable leak.
Dropped; listed under next steps.

**4. Label.** `1` if an `information` move of the same YES direction has its start trade strictly
after the order (chain order) and at most 6 h after the order's time. Orders inside any move's
[start, end] (any kind, either direction) are **undefined** (-1) and excluded from training and
evaluation: they are the move's own flow, not "before" it, and as negatives they would teach the
model that move flow is normal. Orders in the last 6 h of a data window are also undefined (their
future is not observed). Moves of kind `reverted` and `resolution` are not targets: orders before
them are labelled 0, a known weakness (a real pre-move order before a move that later reverted is a
"negative").

**5. Split in time, with embargo.** Train: all of `election_2024` plus `recent_2026` before
2026-11-08 18:00 UTC; gap 6 h; validation 2026-11-09 00:00 to 2026-11-25 18:00; gap 6 h; test
2026-11-26 00:00 to the end of the data (2026-12-13; the last 6 h are unlabelled). The 6 h gaps equal
the label horizon, so no label of a training order looks into the validation period and likewise for
test. The test split is therefore one window only (recent 2026): the per-window breakdown has one
row; election 2024 is never tested, only trained on.

**6. Two models, three baselines, one ablation.** Model A: Isolation Forest (unsupervised);
Model B: gradient boosting on the weak label. Baselines: base rate, "order USD above the market's
trailing p99", and Model A's score used as a classifier. Added: a *market-state-only* gradient
boosting model with the same training procedure, because the label is largely a property of the
market (hot markets move), and without it a good number for Model B would be unexplained.

**7. Choices made on validation, never on test.**
- The number of trees of Model B is the one with the best validation PR-AUC (smoothed), not the
  best log-loss: with a rare, weak label the log-loss optimum is one tree (the base rate).
- `log_prior_mkt_orders` (orders so far in the market) was dropped from the features after
  validation PR-AUC rose without it (0.0175 to 0.0190 on a pilot of 2,000 markets), and it acts as
  a proxy for how far into its life a market is.
- `log_orders_1h` and `log_vol_24h` (market activity) were added for Model B after the same pilot;
  validation PR-AUC of Model B rose from 0.019 to 0.023 on the pilot. They are market-state features, so they
  also feed the ablation.
- Calibration is Platt scaling fitted on the unbiased validation sample (isotonic is reported
  too). Platt is strictly monotone, so it creates no ties in the ranking.
- Reason thresholds were tuned so that about one order in ten has any reason (they are
  descriptive, not a model input).

**8. Sampling.** Models are *fitted* on samples (100k training orders for the Isolation Forest and a separate 1M for its score percentile; every positive plus
2M negatives for B; 3M random validation orders), all orders are *scored*. The sample sizes and the
negative keep rate are stored in the evaluation file.

## Consequences
- Anything that changes `moves.parquet` changes the labels: rerun `score-trades` after `detect-moves`.
- The test set has one window and about 18 days; its confidence intervals are resampled by market
  and are wide for precision@100.
- Wallet features are blank for the first 3 days after each window opens (a wallet that traded the
  day before the data began looks new).

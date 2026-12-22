# Trade anomaly model

> **The 2024 clock.** The tables below were measured before the source's wrong 2024 timestamps were
> repaired. The repaired headline numbers are in the README and on the Results page, and
> [decision 0020](../decisions/0020-real-block-times.md) compares the two. No conclusion changed.

Code: `src/undercurrent/trades/`. Command: `uv run undercurrent score-trades` (about 13 minutes, peak
5.5 GB with 3 workers, on the full data). Outputs: `data/derived/trade_scores.parquet` (one row per
order), `eval/trade_anomaly_eval.json` (every number below), `models/trade_models.joblib`.
Choices and the evidence for them: [decision 0007](../decisions/0007-trade-anomaly-design.md).
Wording: an order is *unusual* or *preceded a move*; nothing here says anything about intent.

## The problem
Score every trade for (A) how unusual it is and (B) how much it looks like flow that comes before a real
price move. There is **no ground truth**: nobody labelled which orders were informed, and "unusual" is
not "informed". So A is unsupervised, B uses a *weak label* from our own move detector, and both are judged
on a later time period against simple baselines.

## Unit of analysis
A **taker order**: the fills of one taker in one block of one market, with the same direction on the YES
scale (buy YES or sell NO = +1). 53.96M fills in the 32,897 market-windows of the move detector become
**32,308,905 orders**. Checked on the raw files: a taker's rows in one transaction never mix YES directions
but do mix (BUY YES, SELL NO), so grouping on YES direction, not on (direction, side), is right; grouping by block
(no tx hash in the warehouse) merges two transactions in about 2.6% of cases. No maker=taker summary rows exist.

## Features (all use only orders before the one scored)
Windows are built from prior indices only; a test changes later trades and requires every earlier feature
to be bit-identical (pure functions, wallet SQL, market stage via the warehouse; plus a negative control).
Timestamps are not monotone in chain order (a few dozen orders, up to 3 minutes), so time windows use the
running maximum of timestamps.

| Group | Features |
|---|---|
| Size (relative to the market's last 500 orders within 7 days, at least 20 prior) | log USD, log(USD / median), percentile rank, share of the last 24 h of volume |
| Execution | log fills (levels swept), slippage = abs logit(VWAP) minus logit(previous order's last price) |
| Wallet so far (taker, all warehouse markets) | log age since first seen as taker or maker, log prior orders, log prior markets, log prior USD, share of prior USD in this market, is_fresh (age < 1 day and < 3 prior orders) |
| Market state | log minutes since previous order, 1 h realised volatility (logit), abs 1 h price change, change x direction (with/against) |
| Odds level | logit of the price of the side pushed |
| Model B only | taker bought (not sold), log orders in the last hour, log trailing 24 h USD |

**Age is truncated by the data windows**: a wallet active before a window opened looks new. Wallet features
are blank (NaN) for the first 3 days of each window, and "fresh" always means "fresh in our data".
**`end_date` is not used by this model** (the rebuilt one uses it with a guard, see below): it comes from a later snapshot and for 74% of markets lies within 24 h of the last
trade (57% before it), so it probably carries hindsight.

## Models
- **A: Isolation Forest** (100 trees, 256 rows each; median-imputed, standardised) fitted on 100k training-period
  orders; the score becomes a percentile against a different 1M-order training sample. Why: needs no labels,
  isolates orders that are rare in many features at once.
- **B: gradient boosting** (`HistGradientBoostingClassifier`, 400 trees, 31 leaves, lr 0.08) on 20 features, trained on
  every positive and 10% of negatives of the training period (2.2M rows, 221,843 positives); tree count by
  validation PR-AUC (it reached the 400 cap: more trees might help slightly); Platt-calibrated on a 3M-order
  random validation sample. Why: tabular, NaN-tolerant, fast on 3x10^7 rows.
- **Ablation: market-state-only boosting** (7 market features, no order or wallet property). Added because the label is
  mostly a property of the market.

## Weak label and its weaknesses
`1` = an `information` move (from `moves.parquet`) in the same YES direction starts in (order, order + 6 h].
Orders inside any move's [start, end] and in the last 6 h of each window are **undefined** and excluded from fitting
and testing (they are the move's own flow, or censored). Base rate on test: 1.62%.
Weaknesses: moves are themselves model outputs (detector recall about 61%, false alarms exist); many causes are public
news, so a positive is not evidence of anything; orders before `reverted`/`resolution` moves count as negatives; moves
cluster, so labels are strongly correlated within a market (hence the market bootstrap); orders just before a start
trade are in the pre-move band by construction.

## Split (time, with 6 h embargoes = the label horizon)
| Set | Period | Orders (labelled) | Positives |
|---|---|---|---|
| Train | election_2024 + recent_2026 before 2026-11-08 18:00 UTC | 21.65M (20.30M) | 221,843 |
| gap | 2026-11-08 18:00 to 11-09 00:00 | 0.22M | |
| Validation | 2026-11-09 00:00 to 2026-11-25 18:00 | 5.46M (4.92M) | 64,137 |
| gap | 2026-11-25 18:00 to 11-26 00:00 | | |
| Test | 2026-11-26 00:00 to the end of data (last 6 h unlabelled) | 4.98M (4.37M) | 70,616 |

The test split is one window (recent_2026) in 9,932 markets; election_2024 is only trained on, so there is no per-window
comparison. Scores of train and validation orders are in-sample.

## Results (test split only; 95% CIs resample markets, 200 times)
| | PR-AUC | ROC-AUC | P@100 | P@1,000 | P@10,000 | Lift of PR-AUC |
|---|---|---|---|---|---|---|
| Base rate | 0.0162 | 0.50 | 0.016 | 0.016 | 0.016 | 1.0 |
| Big-trade rule (USD vs trailing p99, as a score) | 0.0162 (0.0132-0.0197) | 0.52 | 0.00 | 0.014 | 0.017 | 1.0 |
| Model A (Isolation Forest) | 0.0125 (0.0108-0.0143) | 0.40 (0.39-0.42) | 0.03 | 0.006 | 0.008 | 0.77 |
| **Model B** | **0.0387 (0.0341-0.0452)** | **0.74 (0.71-0.77)** | 0.17 (0.00-0.48) | 0.088 (0.03-0.17) | 0.072 (0.05-0.11) | **2.4 (2.1-2.8)** |
| Market-state-only ablation | 0.0397 (0.0336-0.0485) | 0.74 (0.71-0.77) | 0.02 | 0.080 | 0.100 | 2.5 |

The binary big-trade rule (USD above the trailing p99) flags 152,359 orders with precision 0.9% and recall 2.0%, i.e. below the base rate.
Within-market ROC-AUC (mean over 724 markets with 3+ positives): B 0.64, market-state-only 0.64, big-trade 0.56, A 0.45.

**Honest reading.** B beats the base rate by about 2.4x in PR-AUC and the stated baselines clearly. But a model that sees only the market's recent
activity does just as well: **the signal is "this market is about to move", not "this order is informative"**. Order and wallet
features add nothing measurable (permutation importance: order-count in the last hour, 24 h volume, odds level and
volatility lead; wallet features are near zero). Model A is *anti*-correlated with the label (ROC 0.40): the most unusual
orders (huge, one-off, in quiet markets) are less likely to precede a move than ordinary orders in busy markets. "Unusual" is useful
as a description, not as a predictor of moves. P@100 has an interval from 0 to 48% (the top 100 sit in a handful of markets).

**Later check (19 December 2026, `notebooks/undercurrent_models.ipynb`, on a 1-in-10 sample of orders).** Three points above need
correcting or adding. (1) The model memorises markets: PR-AUC is about 0.4 on its training orders against 0.04 on later ones.
(2) Weighting each order by 1/sqrt(orders in its market) and searching the settings on validation raised test PR-AUC from 0.042 to
0.050 (difference 95% interval +0.004 to +0.011). The saved model and the website still use the original. (3) "Adds nothing
measurable" was too strong. In weekly retrainings the full model led the market-only one in both weeks that played no part in
choosing the settings, and one of those two gaps is clear on its own: the lift is small, probably not zero. All of this is
exploratory, because the test weeks were looked at more than once; new data is needed to confirm it.

## The rebuilt model (v2) and a clean test
Code: `trades/recipe.py` (the recipe), `context.py` and `track_record.py` (its new inputs), `unseen.py` (the test). Rules and full
result: [decision 0016](../decisions/0016-an-untouched-test.md). The point estimates above are for the first model, which the website's order list still uses.

**What changed.** 65 inputs instead of 20: the market over 10 minutes to 24 hours, which way the money leans, what the related markets
(same match, same election) are doing, the planned end time, the kind of market, and how the wallet's earlier orders turned out. Smaller
trees (15 leaves), and each order weighted by 1/sqrt(orders in its market). XGBoost, LightGBM, random forests and this scikit-learn
model scored the same within noise, so the choice of inputs mattered and the choice of algorithm did not.

**Result on six weeks nobody had looked at** (4 September to 14 October 2026): PR-AUC 0.068 against 0.039 for the first model and 0.013 for
guessing. A version trained only on earlier weeks scored 0.066 against 0.031. The version without any order or wallet input scored the
same in both tests. **This corrects note (3) above:** the lift from the order and the wallet is not small, it is not there.

**An easier question works far better.** "Does a move of *any* kind start in this market within 6 hours?" reaches PR-AUC 0.92 (guessing
0.28), and its probabilities are accurate. About half of those moves are the market ending; for the others it is 0.55 (guessing 0.13). It
says when, never which way.

## Calibration (test)
Platt scaling on validation: ECE 0.0015 (isotonic 0.0015), Brier 0.01573 vs 0.01591 for the base rate alone. Predicted vs observed:
below 5%, within a few tenths of a point (e.g. 1.5% vs 1.4%, 3.0% vs 2.9%); above, B is over-confident (6.2% vs 5.1%, 11.9% vs 7.7%,
22.5% vs 19.7%) because the base rate rose from 1.3% (validation) to 1.6% (test) while the extremes did not.

## Importance (permutation, drop in test PR-AUC, 1.5M test orders)
log orders in last hour 0.017, odds level 0.010, log 24 h volume 0.010, 1 h volatility 0.008, log USD 0.004, wallet share in market 0.004.

## Breakdown by category (keyword-based, approximate; PR-AUC B / market-only / big-trade / A; base rate)
sports 0.023 / 0.026 / 0.011 / 0.009 (1.2%); crypto 0.046 / 0.047 / 0.032 / 0.027 (3.0%); politics 0.077 / 0.078 / 0.021 / 0.017 (1.9%);
geopolitics 0.089 / 0.096 / 0.022 / 0.018 (2.1%); economy 0.033 / 0.025 / 0.017 / 0.024 (1.5%); other 0.098 / 0.088 / 0.037 / 0.022 (3.0%).

## Reasons
Each order gets up to 4 plain-language reasons from its feature values ("larger than every one of this market's last 500 orders (6107x the
typical order)", "wallet's first order in our data", "swept 13 price levels", "bought YES at 4¢ (longshot)"). 18% of orders have at least one; size,
price and timing reasons need USD 50 or more. The explainer can quote them.

## Case studies (in the eval JSON)
Top 10 test orders by A: USD 182 to 71k orders (most USD 4k+) that are larger than everything the market saw recently (e.g. a USD 71,232 order
in a Taipei mayoral market, 95% of the day's volume); none preceded a move. Top 10 by B: mostly USD 3-1,500 orders in a handful of
hot markets (a Satoshi market, an esports match), 0 of 10 positive, which is the "hot market" effect above; a version restricted to USD 100+ is also stored.
Election 2024 (training period, so in-sample): the most unusual orders in the largest 2024 election market ("Trump wins") are USD 14k-256k orders
on 6 November 2024, many from wallets whose first order in our data it was.

## Limitations and next steps
- Weak, market-level signal; no order-level lift over the market-state ablation. Next: a direction-aware target (does the order
  predict the *sign* of the next move given a move is coming), 6 h/24 h momentum features, a within-market ranking loss.
- One test window and 17 days; no out-of-time test on another period.
- Wallet age is truncated by the data; wallet history ignores activity before the windows.
- Model A rewards large orders in thin markets; it was never validated as a measure of "interesting".
- A point-in-time `end_date` (or an announcements calendar) would allow a time-to-event feature.

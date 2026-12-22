# Order markouts and trader scores

> **The 2024 clock.** The tables below were measured before the source's wrong 2024 timestamps were
> repaired. The repaired headline numbers are in the README and on the Results page, and
> [decision 0020](../decisions/0020-real-block-times.md) compares the two. No conclusion changed.

Code: `src/undercurrent/wallets/`. Command: `uv run undercurrent score-wallets` (5.8 minutes, peak 5.4 GB with
3 workers, on the full data; every order is processed, nothing is sampled). Outputs in `data/derived/`:
`order_markouts.parquet` (one row per taker order, sorted by wallet), `wallet_scores.parquet` (one row per wallet
and period), `eval/traders_eval.json` (every number below), `models/wallet_models.joblib`.
Choices and the evidence for them: [decision 0008](../decisions/0008-trader-scores.md).
Wording: a wallet has an *edge that is or is not distinguishable from luck*, or is *unusual*; nothing here says
anything about intent.

## Why markouts (the trade anomaly lesson)
The trade anomaly model's pre-move classifier turned out to predict "this market is about to move", not "this order is informed":
a market-state-only ablation matched it and wallet features added nothing. A **markout** measures what the price
did after an order *in the order's own direction*. A buyer and a seller at the same moment get opposite
markouts, so the "market is about to move" effect cancels and what is left is direction skill. The turn from
orders to wallets is the next step: one lucky order proves nothing, a wallet whose orders keep being followed by
favourable moves, in many different markets, is evidence.

## Definitions
- `L(p) = logit(clip(p, 0.01, 0.99))`. `markout_h = direction x (L(p_{t+h}) - L(p_fill))` for h = 5 min, 1 h, 6 h,
  24 h. `direction` is +1 for "pushes YES up" (buy YES or sell NO), `p_fill` the order's VWAP on the YES scale.
  `p_{t+h}` is the last trade at or before t+h among trades **strictly after the order's own block** (its own
  fills are excluded). No such trade: the markout is missing (NaN), not zero. If t+h reaches the end of the data
  window the horizon is unobserved: NaN plus a bit in `cut`. Of 20.46M recent-window orders, 98.7% have an
  observed 6 h markout. Timestamps are not monotone in chain order, so "at or before" uses the running maximum of
  timestamps. Checked against a brute-force reimplementation on sampled orders (0 mismatches).
- **Hold-to-resolution return** per $: long YES at p pays (1-p)/p if YES wins and -1 otherwise; a -1 order is long NO
  at 1-p and pays p/(1-p) if NO wins; p clipped to [0.01, 0.99]. Only for markets with a known winner.
- **Periods**: `p1` = recent orders before 19 Nov 2026, **a one-day gap** (the longest horizon: a late p1 order's
  24 h markout would otherwise read p2 prices), `p2` = from 20 Nov. `p2_new` = p2 orders in markets that opened
  after 20 Nov (shares no market with p1). `election_2024` is its own period and `recent_2026` the whole window
  (website default; never used for the persistence test). Each period's scores use only that period's data.

## Wallet features (per period)
Orders, markets, USD, age in our data (first fill in any role), USD-weighted mean markout at 1 h / 6 h / 24 h, hit
rate (share of orders with a positive markout), hold-to-resolution ROI (a p1 order counts only if its market's last
trade was before **19 Nov 00:00 UTC, the end of p1**, so no outcome from the gap or from p2 reaches a p1 field;
the ROI is the only resolution-derived field), concentration (Herfindahl index and top-market share over markets), share of USD in
orders labelled pre-move by the trade anomaly model, a fresh-wallet-big-first-bet flag (first fill in the period, not in the
first 3 days after a window opened, first order in the 99.9th size percentile of p1's fresh wallets), maker share
of volume (from the raw fills).

## Is the edge luck? (cluster-robust t, shrinkage, permutation, FDR)
- **Cluster-robust t.** Orders in one market share news and price, so they are not independent. The
  USD-weighted mean's standard error uses markets as clusters (CR1: `G/(G-1) sum_c u_c^2 / (sum w)^2`, `u_c` the
  cluster's weighted residual sum). Wallets with fewer than 5 markets get an iid floor, and every wallet at least
  0.05 logit.
- **Empirical-Bayes shrinkage.** Observed mean ~ N(true edge, se^2), true edge ~ N(mu0, tau^2); mu0 and tau^2
  by the method of moments over wallets with at least 10 orders in 5 markets (p1: mu0 = -0.19, tau^2 = 0.19 at
  6 h). The edge score is the posterior mean, so thin histories are pulled to the average. (The first, precision-
  weighted estimator collapsed to tau^2 = 0 because a few wallets had a standard error near zero; see the ADR.)
- **Sign-flip permutation test.** Tested wallets: at least 30 orders in 20 markets with a 6 h markout. Under "no
  skill" a market's net markout is as likely negative as positive, so we flip each market's sign at random
  in three Monte Carlo stages (2,000 draws; 100,000 for p < 0.01; 2,000,000 for p < 1e-4) and ask how often the
  total reaches the real one. One-sided: positive edge. The smallest reportable p is 1/2,000,001 = 5e-7, below
  the smallest BH cutoff that matters (0.1 / 26,000 = 3.8e-6) and the same order as the exact minimum for 20
  markets (2^-20 = 9.5e-7); with 10 markets (p >= 1e-3) no wallet could ever be significant.
- **Benjamini-Hochberg** across the tested wallets of each period, at 10% FDR (q < 0.1).

| Period | Wallets | Tested | q < 0.1 | uncorrected p < 0.05 (chance alone: ~5% of tested) |
|---|---|---|---|---|
| p1 | 219,454 | 26,218 | **417** (1.6%) | 1,746 |
| p2 | 135,951 | 17,735 | 238 | 1,084 |
| election_2024 | 387,398 | 24,826 | **3** | 396 (1,241 expected by chance) |

So most wallets are indistinguishable from luck, a small number clearly are not, and in the 2024 window almost none.

## Does skill persist? (the central test)
Wallets active in both periods (p1: at least 10 orders in 5 markets; p2: at least 10 orders in 3 markets with a 6 h
markout): 23,532. Rank by **p1 data only**; measure the USD-weighted 6 h markout in p2 (mean over wallets, wallets
equal weight). The average wallet's p2 markout is -0.19 (takers pay to trade); 95% intervals resample wallets with
the top-decile cut recomputed.

| Ranking from p1 | Top decile p2 | Rest | Top minus rest [95% CI] | Top 100 | Spearman |
|---|---|---|---|---|---|
| **Shrunk edge (ours)** | +0.046 | -0.218 | **+0.263** [0.232, 0.297] | +0.503 | **0.260** [0.248, 0.273] |
| Raw mean markout | -0.021 | -0.210 | +0.189 [0.152, 0.226] | +0.177 | 0.226 |
| Cluster-robust t | +0.071 | -0.221 | +0.291 [0.259, 0.322] | +0.359 | 0.219 |
| Hit rate | +0.110 | -0.225 | **+0.335** [0.298, 0.370] | **+0.599** | 0.182 |
| Total volume | -0.158 | -0.195 | +0.037 [0.010, 0.067] | -0.218 | -0.017 |
| Hold-to-resolution ROI (cutoff 19 Nov) | -0.173 | -0.195 | +0.022 [-0.011, 0.055] | -0.125 | 0.027 |
| Random | -0.198 | -0.191 | -0.008 [-0.041, 0.028] | -0.229 | -0.005 |

- **Skill in the markout persists.** The top decile of p1 is about 0.26 logit better than the rest in p2, and the
  decile table is monotone (p2 markout +0.05 in decile 1 to -0.51 in decile 10; share of wallets positive 55% to
  20%). Volume and hold-to-resolution ROI do not predict it.
- Of the **337 p1 wallets with q < 0.1 that are active in p2, 76% (95% CI 72 to 80%) are still positive**, against
  36% of all evaluated wallets (35% of the non-significant ones).
- **It is not the shared markets.** Restricting p2 outcomes to markets that opened after p1 ended: top minus rest
  +0.281 [0.242, 0.326], Spearman 0.224, 78% of significant wallets still positive.
- Horizon check (not a tuning step): top minus rest +0.20 / +0.26 / +0.29 at 1 h / 6 h / 24 h.
- **Honest comparison.** Shrinkage beats the raw mean everywhere and wins on rank correlation, but the hit rate and
  the t-statistic are as good or better on the top-decile gap; the hit rate also wins on the top 100. Mean markouts
  are heavy-tailed (a few jumps to resolution), so a robust statistic does well. The edge score is the best
  *estimate*; it is not a clear winner as a *ranking*.
- The 6 h horizon, the thresholds and all baselines were fixed before p2 was looked at; nothing was tuned on p2.

## Better rankings, price level, and copying ([decision 0018](../decisions/0018-trader-ranking.md))

Commands: `uv run python scripts/eval_trader_ranking.py --pair dev --out FILE.json` (and `--pair unseen`).
Every order is compared with the average order of the same period at the same side price and
direction; "price part" is what that average alone gives, "excess" is the rest. Dev pair (part 1 to
part 2, 23,532 wallets; 95% ranges from resampling wallets). Gap = average 6 h edge of the top tenth
minus the rest.

| Ranking from part 1 | Gap [range] | Price part | Excess | Top 500 still positive |
|---|---|---|---|---|
| Learned (`gbm_d3_rank`, out of fold) | +0.415 [0.390, 0.444] | +0.304 | +0.111 | 78% |
| Price level only (no results used) | +0.354 [0.322, 0.388] | +0.345 | +0.010 | 62% |
| Hit rate | +0.335 [0.298, 0.373] | +0.219 | +0.116 | 65% |
| Cluster-robust t | +0.291 [0.257, 0.323] | +0.188 | +0.103 | 67% |
| Shrunk edge | +0.264 [0.231, 0.298] | +0.194 | +0.069 | 67% |
| Price-adjusted hit rate, shrunk | +0.224 [0.190, 0.258] | +0.087 | +0.137 | 59% |
| Price-adjusted edge, shrunk | +0.171 [0.141, 0.198] | -0.010 | +0.181 | 44% |

All evaluated wallets: 36% positive. Most of the headline persistence is price level: wallets that
buy at high prices keep doing so, and such orders score better in log-odds whoever places them. A
smaller part is left after removing it.

**One clean test** (scored on 1 September to 13 October, measured on part 1, ranker fixed beforehand,
26,821 wallets): learned +0.401 [0.377, 0.425], hit rate +0.329 [0.299, 0.359], shrunk edge +0.313
[0.286, 0.338]. The learned ranking wins, but after removing price level it does not (+0.091 against
+0.114). Price-adjusted edge and hit rate still separate wallets there (+0.215 and +0.169 in
price-adjusted edge).

**Could you copy them?** Not on this evidence. A follower who enters 5 minutes after each order and
holds to 6 hours, on the top 500 of the learned ranking, gets -1.3 cents per share [-1.7, -0.9]
before any cost (all wallets: -0.8), so -2.3 and -3.3 cents after 1 and 2 cents of cost. No
ranking tried has a follower result whose range is above zero; the best point value among the top
100 (raw mean, +0.8 cents [-1.6, +3.0]) is not distinguishable from zero. This covers only orders
with a trade in the following 5 minutes, and ignores the spread and the follower's own price impact.
In the clean test the learned ranking's top 500 got -0.8 cents [-1.2, -0.4] before cost, and again no
ranking's follower range was above zero (best top-100 point value +1.2 [-0.2, 3.0]).

## After the price is taken out (the follow-up to decision 0018)

Command: `uv run undercurrent score-wallets-adjusted` (about 20 minutes with all checks, `--no-checks`
skips calibration and bucket widths). Code: `wallets/adjusted.py`. Outputs, both new files:
`wallet_scores_adjusted.parquet` and `eval/traders_adjusted_eval.json` (every number below).

Each order's 6 h markout minus the average markout of all orders of the **same period** at the same
side price (16 buckets, those of `ranking.py`) and direction. Then the same statistics as above on
the difference: USD-weighted mean, market-cluster standard error, shrinkage, hit rate minus the hit
rate expected at those prices, sign-flip p and BH q at 10%. "Before" below is the unadjusted test,
"after" the adjusted one.

### How many wallets pass the luck check

"Made-up wallets" (placebo) keep a real wallet's markets, order sizes and prices, but in each
(market, price bucket) get the markout of one random order of the same bucket. They have no skill,
so what they pass is what the test gives away (mean of 3 draws).

| Period | Tested | Before | After | Both | Only before | Only after | Made-up, before | Made-up, after |
|---|---|---|---|---|---|---|---|---|
| p1 | 26,218 | 417 | 747 | 169 | 248 | 578 | 228 | 50 |
| p2 | 17,735 | 238 | 438 | 106 | 132 | 332 | 122 | 34 |
| election_2024 | 24,826 | 3 | 2,633 | 3 | 0 | 2,630 | 0 | 563 |
| recent_2026 | 37,434 | 545 | 1,300 | 242 | 303 | 1,058 | not run | not run |

- **More than half of the old count can come from price alone** (228 of 417 in p1). Wallets that
  pass only before buy high: median 72c, 56% above 70c, against 49c and 8% for all tested.
- **The count after price is NOT a count of skilled wallets.** A large share of orders see no price
  change (22% in p1, 33% in 2024) while the average order at a price loses a little (heavy left
  tail). A wallet in quiet markets then beats the average in every market without gaining
  anything, and a sign-flip test reads that consistency as evidence. 1,965 of the 2,633 passers
  in 2024 have a mean markout within 0.02 of zero; in p1 it is 154 of 747, and the median own
  result of the "only after" wallets is +0.003.
- **So the set to rely on is "both"**: price moved the wallet's way beyond luck, and more than its
  prices explain beyond luck.

### Is the null calibrated?

Share of tested wallets with p < 0.05 (nominal 5%):

| | p1 | p2 | election_2024 |
|---|---|---|---|
| Real adjusted sums, random signs | 5.0% | 5.1% | 4.9% |
| Made-up wallets, adjusted test | 4.7% | 4.8% | **8.3%** |
| of those buying above 70c | **10.4%** | **11.9%** | 7.6% |
| Made-up wallets, unadjusted test, above 70c | **24.5%** | **23.3%** | 4.4% |

The test machinery is right (random signs give the nominal rate). Its assumption, that with no skill
a market's net result is as likely above as below zero, is not: excess markouts are skewed. After
adjustment it is about right overall in the recent window, too generous for buyers of favourites,
and clearly too generous in 2024. The made-up wallets draw each market independently, so they do
not show the quiet-market effect above in full.

### Does it persist?

Wallets active in p1 (10 orders, 5 markets) and p2 (10 orders, 3 markets): 23,532. Share still
positive in p2 (95% ranges from resampling wallets):

| Passed in p1 | Wallets | p2 markout > 0, price in | p2 markout > 0, after price |
|---|---|---|---|
| Before (the old 76%) | 337 | 76% [71, 80] | 65% [60, 70] |
| Both | 138 | 78% [72, 86] | 78% [71, 84] |
| After | 580 | 48% [44, 52] | 79% [75, 82] |
| Only before | 199 | 74% [68, 80] | 56% [49, 63] |
| Only after | 442 | 39% [34, 43] | 79% [75, 83] |
| All | 23,532 | 36% [35, 37] | 45% [44, 46] |

- **The headline weakens, it does not disappear.** The same 337 wallets led all wallets by 40
  points with the price in and by 20 points with it out.
- "Only after" wallets stay above the average at their prices (79%) but mostly do not gain (39%,
  like everyone): that is persistence in the kind of market they trade, or in low costs.
- On markets that opened after p1 (22,081 wallets), after price: before 59%, both 65%, all 44%.

### Checks on the baseline

- Bucket width 1c / 2c / 5c instead of the 16 buckets: p1 "after" count 734 / 638 / 572 (16
  buckets: 747), "both" 163 / 177 / 185 (169); passers still positive in p2 77% to 80%; rank
  correlation of the adjusted edge at least 0.976.
- Leaving each wallet's own orders out of its baseline: the same counts (747, 169), although one
  wallet holds up to 77% of one (thin) price cell.

### Limits

- Only side price and direction are held equal. Sport, time to the end and how fast a market moves
  stay in the difference.
- "Better than its prices suggest" is in log-odds and is not profit.
- Unadjusted and adjusted tests share one assumption (symmetry) that the data does not meet; the
  p2 persistence numbers, which need no such assumption, carry more weight than the counts.
- No made-up-wallet count was computed for the "both" set.

## Unusual-trader score
An Isolation Forest (300 trees x 256 rows) on 12 standardised wallet features (log orders / markets / USD / mean
order size, concentration, top-market share, log age, pre-move share, maker share, clipped 6 h markout, hit rate,
log first-order size of fresh wallets), fitted on 200,000 p1 wallets with at least 5 orders and applied to every
period. The percentile is against the p1 scores. Reasons are the feature percentiles above 95% ("first trade was in
the top 0.1% for size among wallets new to the data", "73% of volume in one market", "6 h markout in the top 1%
(q = 0.04)"), at most three per wallet. The reference for the markout percentile includes thin wallets, so even
the strongest wallets read "top 5%" there; read the q-value instead.

## Case studies (all in `traders_eval.json`)
- **Top edge in p1** (tested wallets, edge +1.4 to +2.9 logit, q 0.0002 to 0.13): all trade **small dollars** (total volume $56 to $7.5k), mostly as snipers on near-decided markets.
  The #2 wallet has 415 orders in 66 markets and 92% positive markouts but traded $736 in total; its orders are $0.40
  at 92c on sports games that then went to 99c. An edge in logit units is not an edge in dollars. In p2, 7 of the 8
  top-10 wallets with p2 data stayed positive (one of the 8 on only 3 orders; two have no p2 orders).
- **Most unusual in election_2024** (percentile 100%): mostly single-market wallets with $5k to $480k, several
  with 57 to 100% of volume before a same-direction move, or a huge first order from a new wallet; none has a
  testable edge. These are unusual, which has many ordinary explanations (market makers, funds, hedgers).
- Markouts of pre-move-labelled orders are +0.77 at 6 h vs -0.08 for the rest: the label does select
  flow that was followed by moves, which is why it could not separate informed from just-in-time.

## Limitations
- **Data windows truncate history**: a wallet's age and prior behaviour start at the window (first 3 days
  excluded from "fresh"); two months of 2024 and two months of 2026 say nothing about other periods. The 2024
  window has almost no significant wallets, so skill is regime-dependent or the tests have less power there.
- **No funding links**: wallets of one person are separate here (a funded-by graph needs RPC data, out of scope).
- **Wash wallets are not excluded**: wash volume cannot create a markout edge by itself, but
  it inflates volume, order counts and the anomaly score. The profile shows the wash fields when the wash file exists.
- **Taker-only**: maker orders are not scored; maker share is a feature only. Markouts treat the taker as the
  informed side, which a market maker is not.
- **Survivorship and selection**: tested wallets need 30 orders in 20 markets; persistence needs activity in both
  periods, so wallets that stopped or were liquidated drop out. Both bias toward persistent traders.
- **Edge is in log-odds, not dollars**, and clipped at 1%/99%, so cheap orders near resolution are over-rewarded
  (dust snipers above). The null centres at zero while the average taker earns -0.19, so the test is conservative for
  positive edge. Sign-flip draws are shared across wallets within a block (each p-value is still valid alone).
- Persistence is a statement about a 5-week and a 3-week period; a shared market-level momentum is controlled only
  by the new-markets check.

## Architecture notes
- `wallets/markouts.py` (pure markout and resolution maths), `stats.py` (cluster t, EB, sign-flip, BH),
  `stages.py` (workers: markouts per market chunk, wallet sums per address bucket, one fills scan), `scores.py`
  (period statistics, Isolation Forest, reasons), `evaluate.py` (persistence and baselines), `run.py` (orchestration,
  guards, evaluation file), `periods.py` (period definitions).
- `adjusted.py`: the price-adjusted scores, calibration and comparison (above). The API adds
  `edge_adj`, `q_adj` and friends when its file exists (sort `edge_adjusted`, the website's default;
  its "unlikely to be luck" filter needs a pass both before and after), and serves
  `GET /api/eval/traders-adjusted` and `GET /api/eval/trader-ranking`.
- `api/wallets.py`: `GET /api/wallets` (sort unusual / edge / volume; min_orders, significant_only, q prefix, window,
  limit, offset; window is `recent_2026`, `p1`, `p2` or `election_2024`), `GET /api/wallets/{address}`,
  `GET /api/eval/traders`. All read parquet inside the query and degrade to empty or 404 when a file is missing; the
  profile adds `wallet_wash.parquet` (wash_usd, wash_share, cluster_id, linked_group_id) when it exists.
  Real-data timings: feed 40 to 90 ms, profile 180 ms, evaluation 3 ms.
- Web: `/wallets` (Traders), `/wallets/:address`; `Address.tsx` now links every wallet address to its page (with a
  separate copy button); types and formatters in `web/src/walletApi.ts`, styles in `web/src/wallets.css`.
- Pipeline data flow: `trade_scores.parquet` + warehouse -> `order_markouts.parquet` (sorted by wallet) -> wallet
  sums per period -> `wallet_scores.parquet`. Trial runs (`--limit-markets`) write to `derived/dev/`.
- Memory: peak 5.3 GB in the scoring stage (main process holds 1M wallet-period rows); the heavy stages stay at
  4.1 GB with three workers.
